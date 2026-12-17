"""Registration ownership, compatibility and factory provenance."""

from contextlib import ExitStack, closing
import os
import select
import sys
from types import SimpleNamespace
import unittest
from unittest import mock

import exit_notice
import linux_events
import native_metrics


class LinuxRegistrationTests(unittest.TestCase):
    def test_native_tokens_are_live_distinct_and_released_without_raw_close(self):
        tokens, releases = [], []

        def call(name, *args):
            if name == "ccc_exit_release":
                releases.append(args[0])
                return 0
            self.assertEqual((name, args[:2]), ("ccc_exit_register", (-1, 12)))
            tokens.append(args[2])
            return 40 + len(tokens) - 1

        with mock.patch.object(native_metrics, "call", side_effect=call), \
                mock.patch.object(os, "pidfd_open", create=True) as legacy, \
                mock.patch.object(os, "close") as close:
            with ExitStack() as stack:
                self.assertEqual(linux_events._register_pid(stack, 12, True), 40)
                self.assertEqual(linux_events._register_pid(stack, 12, True), 41)
                self.assertNotEqual(tokens[0], tokens[1])
                self.assertEqual(releases, tokens)
            self.assertEqual(releases, tokens + list(reversed(tokens)))
            legacy.assert_not_called()
            close.assert_not_called()

    def test_unavailable_and_pre_registration_error_use_legacy_once(self):
        for result in (None, -1):
            with self.subTest(result=result):
                def call(name, *args):
                    return 0 if name == "ccc_exit_release" else result
                with mock.patch.object(native_metrics, "call", side_effect=call), \
                        mock.patch.object(os, "pidfd_open", return_value=71, create=True) as legacy, \
                        mock.patch.object(os, "close") as close:
                    with ExitStack() as stack:
                        self.assertEqual(linux_events._register_pid(stack, 12, True), 71)
                    legacy.assert_called_once_with(12)
                    close.assert_called_once_with(71)

    def test_old_library_without_release_never_attempts_native_registration(self):
        register = mock.Mock(return_value=42)
        with mock.patch.object(native_metrics, "_functions", {"ccc_exit_register": register}), \
                mock.patch.object(os, "pidfd_open", return_value=71, create=True), \
                mock.patch.object(os, "close") as close:
            with ExitStack() as stack:
                self.assertEqual(linux_events._register_pid(stack, 12, True), 71)
            register.assert_not_called()
            close.assert_called_once_with(71)

    def test_esrch_does_not_retry_pid(self):
        def call(name, *args):
            return 0 if name == "ccc_exit_release" else -2
        with mock.patch.object(native_metrics, "call", side_effect=call) as native, \
                mock.patch.object(os, "pidfd_open", create=True) as legacy, \
                mock.patch.object(os, "close") as close:
            with ExitStack() as stack:
                self.assertIsNone(linux_events._register_pid(stack, 12, True))
            self.assertEqual(native.call_count, 3)
            legacy.assert_not_called()
            close.assert_not_called()

    def test_interrupt_and_error_release_armed_token(self):
        for error in (KeyboardInterrupt, RuntimeError):
            with self.subTest(error=error):
                releases = []
                def call(name, *args):
                    if name == "ccc_exit_release":
                        releases.append(args[0])
                        return 0
                    raise error()
                with mock.patch.object(native_metrics, "call", side_effect=call), \
                        mock.patch.object(os, "pidfd_open", create=True) as legacy:
                    with self.assertRaises(error):
                        with ExitStack() as stack:
                            linux_events._register_pid(stack, 12, True)
                    self.assertEqual(len(releases), 2)
                    self.assertEqual(releases[0], releases[1])
                    legacy.assert_not_called()

    def test_unexpected_result_never_retries_pid(self):
        for result in (True, -3, 2 ** 31, "bad"):
            with self.subTest(result=result):
                def call(name, *args):
                    return 0 if name == "ccc_exit_release" else result
                with mock.patch.object(native_metrics, "call", side_effect=call), \
                        mock.patch.object(os, "pidfd_open", create=True) as legacy:
                    with self.assertRaises(OSError):
                        with ExitStack() as stack:
                            linux_events._register_pid(stack, 12, True)
                    legacy.assert_not_called()

    def test_mock_factories_cannot_be_enabled_by_wait_guard_override(self):
        with mock.patch.object(sys, "platform", "linux"), \
                mock.patch.object(linux_events, "_native_sources", return_value=True), \
                mock.patch.object(os, "pidfd_open", return_value=71, create=True), \
                mock.patch.object(select, "poll", create=True), \
                mock.patch.object(native_metrics, "call") as native, \
                mock.patch.object(os, "close") as close:
            self.assertFalse(linux_events._can_register((12,)))
            with linux_events.watch(pids=[12]):
                pass
            native.assert_not_called()
            close.assert_called_once_with(71)

    def test_owner_scope_preserves_legacy_registration(self):
        with mock.patch.object(linux_events, "_can_register", return_value=True), \
                mock.patch.object(os, "pidfd_open", return_value=71, create=True), \
                mock.patch.object(select, "poll", create=True), \
                mock.patch.object(native_metrics, "call") as native, \
                mock.patch.object(os, "close") as close:
            with linux_events.watch(owner=90, pids=[12]):
                pass
            native.assert_not_called()
            close.assert_called_once_with(71)

    def test_invalid_batches_cannot_register_natively(self):
        for pids in ((), (True,), (1,), (2 ** 31,), (12,) * 9, (12, 12)):
            with self.subTest(pids=pids):
                self.assertFalse(linux_events._can_register(pids))

    def test_poll_registration_failure_releases_native_ownership(self):
        def call(name, *args):
            return 0 if name == "ccc_exit_release" else 42
        poller = mock.Mock()
        poller.register.side_effect = RuntimeError("poll registration failed")
        with mock.patch.object(linux_events, "_can_register", return_value=True), \
                mock.patch.object(select, "poll", return_value=poller, create=True), \
                mock.patch.object(native_metrics, "call", side_effect=call) as native, \
                mock.patch.object(os, "close") as close:
            with self.assertRaises(RuntimeError):
                with linux_events.watch(pids=[12]):
                    pass
            self.assertEqual([c.args[0] for c in native.call_args_list],
                             ["ccc_exit_release", "ccc_exit_register", "ccc_exit_release"])
            close.assert_not_called()


class MacRegistrationTests(unittest.TestCase):
    def test_native_success_and_esrch_do_not_register_again(self):
        for result, expected in ((0, True), (-2, False)):
            with self.subTest(result=result):
                queue = mock.Mock()
                with mock.patch.object(native_metrics, "call", return_value=result) as native:
                    self.assertIs(exit_notice._register(queue, 9, 12), expected)
                    native.assert_called_once_with("ccc_exit_register", 9, 12, 12)
                queue.control.assert_not_called()

    def test_pre_registration_failure_uses_same_pid(self):
        for result in (None, -1):
            with self.subTest(result=result):
                queue = mock.Mock()
                with mock.patch.object(native_metrics, "call", return_value=result), \
                        mock.patch.object(select, "kevent", create=True) as event, \
                        mock.patch.multiple(select, KQ_FILTER_PROC=-5, KQ_EV_ADD=1,
                                            KQ_EV_ONESHOT=16, KQ_NOTE_EXIT=0x80000000,
                                            create=True):
                    self.assertTrue(exit_notice._register(queue, 9, 12))
                    self.assertEqual(event.call_args.args, (12,))
                    queue.control.assert_called_once_with([event.return_value], 0)

    def test_mock_queue_uses_legacy_and_closes_on_success_or_error(self):
        for failure in (False, True):
            with self.subTest(failure=failure):
                queue = mock.Mock()
                queue.control.side_effect = (
                    RuntimeError("registration failed") if failure
                    else [[], [SimpleNamespace(ident=12)]]
                )
                with mock.patch.object(sys, "platform", "darwin"), \
                        mock.patch.object(select, "kqueue", return_value=queue, create=True), \
                        mock.patch.object(select, "kevent", create=True), \
                        mock.patch.multiple(select, KQ_FILTER_PROC=-5, KQ_EV_ADD=1,
                                            KQ_EV_ONESHOT=16, KQ_NOTE_EXIT=0x80000000,
                                            create=True), \
                        mock.patch.object(exit_notice, "_native_exits", return_value=None), \
                        mock.patch.object(native_metrics, "call") as native:
                    outstanding = mock.Mock(side_effect=[True, True, False])
                    if failure:
                        with self.assertRaises(RuntimeError):
                            exit_notice.wait_exit([12], outstanding)
                    else:
                        self.assertTrue(exit_notice.wait_exit([12], outstanding))
                    native.assert_not_called()
                    queue.close.assert_called_once_with()

    @unittest.skipUnless(sys.platform == "darwin" and hasattr(select, "kqueue"),
                         "requires a real macOS kqueue")
    def test_real_queue_registration_lifecycle(self):
        with closing(select.kqueue()) as queue:
            descriptor = exit_notice._native_queue(queue, [os.getpid()])
            self.assertEqual(descriptor, queue.fileno())
            result = native_metrics.call("ccc_exit_register", descriptor, os.getpid(), 1)
            if result is None or result == -1:
                self.skipTest("native registration unavailable on this host")
            self.assertEqual(result, 0)
            self.assertEqual(queue.fileno(), descriptor)
