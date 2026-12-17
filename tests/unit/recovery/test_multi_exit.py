import select
import unittest
from unittest.mock import Mock, patch

import linux_events
import native_metrics

from .test_native_exit import darwin_wait, linux_watch


def many_call(queue, values):
    return ("ccc_exit_many", queue, *values, *([-1] * (8 - len(values))))


class MultiExitAdapterTests(unittest.TestCase):
    def test_optional_scalar_validation_and_interrupt(self):
        self.assertEqual(native_metrics._OPTIONAL_SCALAR_ARITY["ccc_exit_many"], 9)
        args = (-1, 70, 71, 72, -1, -1, -1, -1, -1)
        with patch.object(native_metrics, "_load", return_value={}):
            self.assertIsNone(native_metrics.call("ccc_exit_many", *args))
        function = Mock(return_value=7)
        with patch.object(native_metrics, "_load", return_value={"ccc_exit_many": function}):
            self.assertEqual(native_metrics.call("ccc_exit_many", *args), 7)
            invalid = (args[:-1], (*args, -1),
                       (-1, True, *args[2:]), (-1, 2 ** 63, *args[2:]))
            for values in invalid:
                self.assertEqual(native_metrics.call("ccc_exit_many", *values), -1)
            function.assert_called_once_with(*args)
            function.side_effect = KeyboardInterrupt
            with self.assertRaises(KeyboardInterrupt):
                native_metrics.call("ccc_exit_many", *args)


class DarwinMultiExitTests(unittest.TestCase):
    def test_simultaneous_exits(self):
        for count in (3, 8):
            pids = list(range(41, 41 + count))
            with self.subTest(count=count), darwin_wait(pids, (1 << count) - 1) as (run, queue, native):
                self.assertTrue(run())
                native.assert_called_once()
                args = native.call_args.args
                self.assertEqual(args[:2], ("ccc_exit_many", 7))
                self.assertCountEqual(args[2:2 + count], pids)
                self.assertEqual(args[2 + count:], (-1,) * (8 - count))
                self.assertEqual(queue.control.call_count, count)
                self.assertTrue(queue.closed)

    def test_partial_exits_recheck_and_select_remaining_abi(self):
        for count in (3, 8):
            pids = list(range(41, 41 + count))
            checks = (True, True, True, False)
            with self.subTest(count=count), darwin_wait(pids, 0, checks=checks) as (run, queue, native):
                native.side_effect = [1, (1 << (count - 1)) - 1]
                self.assertTrue(run())
                self.assertEqual(native.call_count, 2)
                first, second = [call.args for call in native.call_args_list]
                remaining = set(first[3:2 + count])
                self.assertEqual(second[1], 7)
                if count == 3:
                    self.assertEqual(second[0], "ccc_exit_wait")
                    self.assertEqual(set(second[2:]), remaining)
                else:
                    self.assertEqual(second[0], "ccc_exit_many")
                    self.assertEqual(set(second[2:2 + count - 1]), remaining)
                    self.assertEqual(second[-1], -1)
                self.assertEqual(queue.control.call_count, count)
                self.assertTrue(queue.closed)

    def test_absent_symbol_and_preconsumption_fallback(self):
        for count in (3, 8):
            pids = list(range(41, 41 + count))
            for result in (None, -1):
                with self.subTest(count=count, result=result), darwin_wait(pids, result) as (run, queue, native):
                    self.assertTrue(run())
                    native.assert_called_once()
                    args = native.call_args.args
                    self.assertEqual(args, many_call(7, args[2:2 + count]))
                    self.assertCountEqual(args[2:2 + count], pids)
                    queue.control.assert_called_with(None, count)
                    self.assertEqual(queue.control.call_count, count + 1)
                    self.assertTrue(queue.closed)

    def test_invalid_consumed_masks_never_rewait(self):
        for count in (3, 8):
            pids = list(range(41, 41 + count))
            for result in (-2, 0, 1 << count, "invalid", True):
                with self.subTest(count=count, result=result), darwin_wait(pids, result) as (run, queue, native):
                    with self.assertRaises(OSError):
                        run()
                    native.assert_called_once()
                    self.assertEqual(queue.control.call_count, count)
                    self.assertTrue(queue.closed)

    def test_interrupts_close_registered_queue(self):
        for count in (3, 8):
            pids = list(range(41, 41 + count))
            with self.subTest(count=count), darwin_wait(pids, 1) as (run, queue, native):
                native.side_effect = KeyboardInterrupt
                with self.assertRaises(KeyboardInterrupt):
                    run()
                self.assertEqual(queue.control.call_count, count)
                self.assertTrue(queue.closed)


class LinuxMultiExitTests(unittest.TestCase):
    def test_simultaneous_exits_and_fd_lifecycle(self):
        for count in (3, 8):
            pids = list(range(41, 41 + count))
            with self.subTest(count=count):
                with linux_watch(pids, (1 << count) - 1) as (wait, poller, native, closed):
                    self.assertCountEqual(wait(), pids)
                    self.assertEqual(wait(), [])
                    native.assert_called_once_with(*many_call(-1, tuple(range(70, 70 + count))))
                    poller.poll.assert_not_called()
                    self.assertEqual(poller.unregister.call_count, count)
                    closed.assert_not_called()
                self.assertEqual(closed.call_count, count)
                self.assertCountEqual([call.args[0] for call in closed.call_args_list], range(70, 70 + count))

    def test_partial_masks_preserve_positions_and_remaining_abi(self):
        for count in (3, 8):
            pids = list(range(41, 41 + count))
            with self.subTest(count=count):
                with linux_watch(pids, 1 << (count - 1)) as (wait, poller, native, closed):
                    self.assertEqual(wait(), [pids[-1]])
                    native.assert_called_once_with(*many_call(-1, tuple(range(70, 70 + count))))
                    poller.unregister.assert_called_once_with(70 + count - 1)
                    native.return_value = (1 << (count - 1)) - 1
                    self.assertCountEqual(wait(), pids[:-1])
                    if count == 3:
                        self.assertEqual(native.call_args.args, ("ccc_exit_wait", -1, 70, 71))
                    else:
                        self.assertEqual(native.call_args.args, many_call(-1, tuple(range(70, 70 + count - 1))))
                    self.assertEqual(wait(), [])
                    self.assertEqual(native.call_count, 2)
                    poller.poll.assert_not_called()
                    self.assertEqual(poller.unregister.call_count, count)
                    closed.assert_not_called()
                self.assertEqual(closed.call_count, count)

    def test_fallback_uses_same_registered_descriptors(self):
        for count in (3, 8):
            pids = list(range(41, 41 + count))
            descriptors = tuple(range(70, 70 + count))
            events = [(fd, select.POLLHUP) for fd in descriptors]
            for result in (None, -1, 0, 1 << count, True):
                with self.subTest(count=count, result=result):
                    with linux_watch(pids, result, events=events) as (wait, poller, native, closed):
                        self.assertCountEqual(wait(), pids)
                        self.assertEqual(wait(), [])
                        native.assert_called_once_with(*many_call(-1, descriptors))
                        poller.poll.assert_called_once_with()
                        self.assertEqual(poller.unregister.call_count, count)
                        closed.assert_not_called()
                    self.assertEqual(closed.call_count, count)

    def test_errors_and_interrupts_close_without_fallback(self):
        for count in (3, 8):
            pids = list(range(41, 41 + count))
            for failure in (OSError, KeyboardInterrupt):
                with self.subTest(count=count, failure=failure):
                    with linux_watch(pids, -2) as (wait, poller, native, closed):
                        if failure is KeyboardInterrupt:
                            native.side_effect = KeyboardInterrupt
                        with self.assertRaises(failure):
                            wait()
                        native.assert_called_once()
                        poller.poll.assert_not_called()
                        poller.unregister.assert_not_called()
                    self.assertEqual(closed.call_count, count)

    def test_mixed_sources_and_mocked_factories_keep_legacy(self):
        for count in (3, 8):
            pids = list(range(41, 41 + count))
            for owner, paths in ((9, ()), (None, ("/watched",))):
                with self.subTest(count=count, owner=owner, paths=paths):
                    with linux_watch(pids, 1, owner=owner, paths=paths) as (wait, poller, native, closed):
                        self.assertEqual(wait(), [41])
                        native.assert_not_called()
                        poller.poll.assert_called_once_with()
            with patch.object(linux_events.os, "pidfd_open", Mock(), create=True):
                with patch.object(native_metrics, "call") as native:
                    processes = dict(zip(range(70, 70 + count), pids))
                    self.assertIsNone(linux_events._native_events(processes))
                    native.assert_not_called()
