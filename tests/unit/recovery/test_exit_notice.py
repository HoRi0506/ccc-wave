"""Mock-only tests, including on hosts without kqueue."""

import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

import exit_notice


def event(pid):
    return SimpleNamespace(ident=pid)


class WaitExitTests(unittest.TestCase):
    def setUp(self):
        platform = patch.object(sys, "platform", "darwin")
        platform.start()
        self.addCleanup(platform.stop)
        self.queue = Mock()
        self.queue.control.return_value = []
        self.api = SimpleNamespace(
            kqueue=Mock(return_value=self.queue),
            kevent=Mock(side_effect=lambda pid, **kw: SimpleNamespace(
                ident=pid, **kw)),
            KQ_FILTER_PROC=-5,
            KQ_EV_ADD=1,
            KQ_EV_ONESHOT=16,
            KQ_NOTE_EXIT=0x80000000,
        )
        patcher = patch.object(exit_notice, "select", self.api)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_initially_clear_does_not_open_queue(self):
        predicate = Mock(return_value=False)
        self.assertIs(exit_notice.wait_exit([11], predicate), True)
        predicate.assert_called_once_with()
        self.api.kqueue.assert_not_called()

    def test_invalid_inputs_are_rejected_before_predicate(self):
        class IntSubclass(int):
            pass

        class ListSubclass(list):
            pass

        invalid = [None, (), {11}, "11", 11, ListSubclass([11]),
                   [True], [False], [1], [0], [-2], [2.0], ["2"],
                   [None], [IntSubclass(2)], [11, 11], [11, True]]
        predicate = Mock(return_value=False)
        for pids in invalid:
            with self.subTest(pids=pids):
                with self.assertRaises(ValueError):
                    exit_notice.wait_exit(pids, predicate)
        predicate.assert_not_called()
        self.api.kqueue.assert_not_called()

    def test_empty_input_rechecks_without_waiting(self):
        for remaining in (False, True):
            with self.subTest(remaining=remaining):
                predicate = Mock(side_effect=[True, remaining])
                self.assertIs(exit_notice.wait_exit([], predicate),
                              not remaining)
        self.queue.control.assert_not_called()
        self.assertEqual(self.queue.close.call_count, 2)

    def test_rechecks_after_registration(self):
        predicate = Mock(side_effect=[True, False])
        self.assertIs(exit_notice.wait_exit([11], predicate), True)
        change = self.queue.control.call_args.args[0][0]
        self.assertEqual(vars(change), dict(
            ident=11, filter=-5, flags=17, fflags=0x80000000))
        self.queue.control.assert_called_once_with([change], 0)
        self.queue.close.assert_called_once_with()

    def test_exit_batches_block_and_recheck(self):
        self.queue.control.side_effect = [[], [], [event(11)], [event(22)]]
        predicate = Mock(side_effect=[True, True, True, False])
        self.assertIs(exit_notice.wait_exit([11, 22], predicate), True)
        self.assertEqual(self.queue.control.call_args_list[2:],
                         [call(None, 2), call(None, 1)])
        self.assertEqual(predicate.call_count, 4)
        self.queue.close.assert_called_once_with()

    def test_residual_descendants_return_false(self):
        self.queue.control.side_effect = [[], [event(11)]]
        predicate = Mock(return_value=True)
        self.assertIs(exit_notice.wait_exit([11], predicate), False)
        self.assertEqual(predicate.call_count, 3)
        self.queue.control.assert_called_with(None, 1)
        self.queue.close.assert_called_once_with()

    def test_vanished_leader_is_not_waited_for(self):
        self.queue.control.side_effect = [ProcessLookupError(), [], [event(22)]]
        predicate = Mock(side_effect=[True, True, False])
        self.assertIs(exit_notice.wait_exit([11, 22], predicate), True)
        self.queue.control.assert_called_with(None, 1)
        self.queue.close.assert_called_once_with()

    def test_all_vanished_rechecks_and_returns(self):
        for remaining in (False, True):
            with self.subTest(remaining=remaining):
                self.queue.control.side_effect = ProcessLookupError()
                predicate = Mock(side_effect=[True, remaining])
                self.assertIs(exit_notice.wait_exit([11], predicate),
                              not remaining)
        self.assertEqual(self.queue.control.call_count, 2)
        self.assertEqual(self.queue.close.call_count, 2)

    def test_registration_errors_propagate_and_close(self):
        for error in (PermissionError("denied"), OSError("failed")):
            with self.subTest(error=error):
                self.queue.control.side_effect = error
                with self.assertRaises(type(error)) as caught:
                    exit_notice.wait_exit([11], Mock(return_value=True))
                self.assertIs(caught.exception, error)
        self.assertEqual(self.queue.close.call_count, 2)

    def test_wait_error_closes_queue(self):
        self.queue.control.side_effect = [[], PermissionError("denied")]
        with self.assertRaises(PermissionError):
            exit_notice.wait_exit([11], Mock(return_value=True))
        self.queue.close.assert_called_once_with()

    def test_predicate_error_closes_queue(self):
        predicate = Mock(side_effect=[True, RuntimeError("host failed")])
        with self.assertRaises(RuntimeError):
            exit_notice.wait_exit([11], predicate)
        self.queue.close.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
