"""Deterministic Python pidfd fallback coverage without Linux syscalls."""
from contextlib import ExitStack
import errno
import unittest
from unittest import mock

import linux_events


class GoneLeaderTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.pid = 4242
        self.error = OSError(errno.EINVAL, "pidfd leader unavailable")
        self.pidfd_open = stack.enter_context(mock.patch.object(
            linux_events.os, "pidfd_open", create=True,
            side_effect=self.error,
        ))
        self.kill = stack.enter_context(mock.patch.object(
            linux_events.os, "kill", create=True,
            side_effect=ProcessLookupError(errno.ESRCH, "leader gone"),
        ))
        self.poller = mock.Mock()
        self.poller.poll.side_effect = AssertionError("unexpected polling")
        stack.enter_context(mock.patch.object(
            linux_events.select, "poll", create=True,
            return_value=self.poller,
        ))
        stack.enter_context(mock.patch.object(
            linux_events, "_can_register", return_value=False,
        ))
        stack.enter_context(mock.patch.object(
            linux_events, "_native_sources", return_value=False,
        ))
        stack.enter_context(mock.patch.object(
            linux_events.native_metrics, "call",
            side_effect=AssertionError("unexpected native call"),
        ))

    def assert_original_error(self, pid):
        with self.assertRaises(OSError) as caught:
            with linux_events.watch(pids=[pid]):
                self.fail("registration should propagate the original error")
        self.assertIs(caught.exception, self.error)
        self.poller.poll.assert_not_called()

    def test_gone_leader_with_held_group_returns_false(self):
        outstanding = mock.Mock(return_value=True)

        self.assertIs(linux_events.wait_exit([self.pid], outstanding), False)

        self.pidfd_open.assert_called_once_with(self.pid)
        self.kill.assert_called_once_with(self.pid, 0)
        self.assertEqual(outstanding.call_count, 2)
        self.assertIs(outstanding.return_value, True)
        self.poller.register.assert_not_called()
        self.poller.poll.assert_not_called()

    def test_group_clear_after_gone_leader_returns_true(self):
        outstanding = mock.Mock(side_effect=[True, False])

        self.assertIs(linux_events.wait_exit([self.pid], outstanding), True)

        self.pidfd_open.assert_called_once_with(self.pid)
        self.kill.assert_called_once_with(self.pid, 0)
        self.assertEqual(outstanding.call_count, 2)
        self.poller.register.assert_not_called()
        self.poller.poll.assert_not_called()

    def test_present_process_preserves_original_einval(self):
        self.kill.side_effect = None
        self.kill.return_value = None

        self.assert_original_error(self.pid)

        self.kill.assert_called_once_with(self.pid, 0)

    def test_denied_existence_check_preserves_original_einval(self):
        self.kill.side_effect = PermissionError(errno.EPERM, "denied")

        self.assert_original_error(self.pid)

        self.kill.assert_called_once_with(self.pid, 0)

    def test_ambiguous_existence_check_preserves_original_einval(self):
        self.kill.side_effect = OSError(errno.EIO, "ambiguous")

        self.assert_original_error(self.pid)

        self.kill.assert_called_once_with(self.pid, 0)

    def test_unrelated_pidfd_errors_do_not_check_existence(self):
        for code in (errno.EPERM, errno.EACCES, errno.EBADF,
                     errno.ENOSYS, errno.EIO):
            with self.subTest(errno=code):
                self.error = OSError(code, "unrelated pidfd error")
                self.pidfd_open.side_effect = self.error

                self.assert_original_error(self.pid)

                self.kill.assert_not_called()

    def test_invalid_pids_do_not_check_existence(self):
        class PidSubclass(int):
            pass

        for pid in (True, False, None, "2", 2.0, PidSubclass(2),
                    -1, 0, 1, 2 ** 31):
            with self.subTest(pid=pid, pid_type=type(pid)):
                self.assert_original_error(pid)
                self.kill.assert_not_called()

    def test_valid_pid_boundaries_allow_missing_process_check(self):
        for pid in (2, 2 ** 31 - 1):
            with self.subTest(pid=pid):
                self.kill.reset_mock()
                with linux_events.watch(pids=[pid]) as wait:
                    self.assertEqual(wait(), [])
                self.kill.assert_called_once_with(pid, 0)
        self.poller.register.assert_not_called()
        self.poller.poll.assert_not_called()

    def test_existing_process_lookup_error_still_skips_without_kill(self):
        self.pidfd_open.side_effect = ProcessLookupError(
            errno.ESRCH, "leader gone",
        )

        with linux_events.watch(pids=[self.pid]) as wait:
            self.assertEqual(wait(), [])

        self.kill.assert_not_called()
        self.poller.register.assert_not_called()
        self.poller.poll.assert_not_called()
