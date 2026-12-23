"""Child count and pending decisions using real locks without process signals."""

import errno
import fcntl
import os
import sys
import tempfile
import unittest
from contextlib import ExitStack, contextmanager, nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import child_hold
import child_watch


class IntSubclass(int):
    pass


@contextmanager
def locks(states):
    with tempfile.TemporaryDirectory() as temporary, ExitStack() as stack:
        folder = Path(temporary)
        held = set()
        for occupied in states:
            fd = stack.enter_context(child_hold.lease(folder))
            if occupied:
                held.add(os.fstat(fd).st_ino)
            else:
                fcntl.flock(fd, fcntl.LOCK_UN)
        with os.scandir(folder) as entries:
            ordered = list(entries)
        bits = [int(entry.inode() in held) for entry in ordered]
        yield folder, ordered, bits


def native_count(name, width, mask):
    if name != "ccc_child_count":
        raise AssertionError(name)
    return sum(1 for index in range(width) if mask & (1 << index))


class ChildCountTest(unittest.TestCase):
    def count(self, folder, entries, module):
        with mock.patch.dict(sys.modules, {"native_metrics": module}):
            with mock.patch.object(child_hold.os, "scandir",
                                   return_value=nullcontext(iter(entries))):
                return child_hold.remaining(folder)

    def test_real_locks_chunk_boundaries_and_mixed_masks(self):
        cases = [[True] * size for size in (0, 1, 31, 32, 33, 65, 96)]
        cases += [[False] * 33, [index % 3 != 1 for index in range(70)]]
        for states in cases:
            with self.subTest(size=len(states), occupied=sum(states)):
                with locks(states) as (folder, entries, bits):
                    native = mock.Mock(side_effect=native_count)
                    actual = self.count(folder, entries, SimpleNamespace(call=native))
                    self.assertIs(type(actual), int)
                    self.assertEqual(actual, sum(states))
                    expected = []
                    for start in range(0, len(bits), 32):
                        chunk = bits[start:start + 32]
                        mask = sum(bit << index for index, bit in enumerate(chunk))
                        expected.append(mock.call("ccc_child_count", len(chunk), mask))
                    self.assertEqual(native.call_args_list, expected)
                    for args, _ in native.call_args_list:
                        self.assertTrue(all(type(value) is int for value in args[1:]))

    def test_unrelated_files_do_not_create_an_empty_batch(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            (folder / "other").touch()
            (folder / ".child-invalid.lock").touch()
            native = mock.Mock()
            with mock.patch.dict(sys.modules, {"native_metrics": SimpleNamespace(call=native)}):
                self.assertEqual(child_hold.remaining(folder), 0)
            native.assert_not_called()

    def test_bad_results_and_optional_native_failures(self):
        responses = [None, -1, 0, 1, 3, True, False, 2.0, "2", IntSubclass(2)]
        modules = [None, SimpleNamespace()]
        for response in responses:
            modules.append(SimpleNamespace(call=mock.Mock(return_value=response)))
        for error in (RuntimeError("native"), OSError("native"), TypeError("native")):
            modules.append(SimpleNamespace(call=mock.Mock(side_effect=error)))
        with locks([True, False, True]) as (folder, entries, bits):
            for module in modules:
                with self.subTest(module=module):
                    self.assertEqual(self.count(folder, entries, module), 2)

    def test_shared_probe_does_not_conflict_with_another_shared_lock(self):
        with locks([False]) as (folder, entries, bits):
            fd = os.open(folder / entries[0].name, os.O_RDONLY)
            try:
                fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
                self.assertEqual(self.count(folder, entries, None), 0)
            finally:
                os.close(fd)

    def test_validation_and_unexpected_flock_errors_propagate_and_close(self):
        for invalid in (False, True):
            with self.subTest(invalid=invalid), locks([True]) as (folder, entries, bits):
                if invalid:
                    os.chmod(folder / entries[0].name, 0o644)
                native = mock.Mock()
                with ExitStack() as stack:
                    stack.enter_context(mock.patch.dict(
                        sys.modules, {"native_metrics": SimpleNamespace(call=native)}))
                    close = stack.enter_context(mock.patch.object(os, "close", wraps=os.close))
                    if not invalid:
                        stack.enter_context(mock.patch.object(
                            fcntl, "flock", side_effect=OSError(errno.EIO, "probe")))
                    with self.assertRaises(OSError) as caught:
                        child_hold.remaining(folder)
                    self.assertEqual(caught.exception.errno, errno.EINVAL if invalid else errno.EIO)
                    close.assert_called_once()
                    closed_fd = close.call_args[0][0]
                with self.assertRaises(OSError) as closed:
                    os.fstat(closed_fd)
                self.assertEqual(closed.exception.errno, errno.EBADF)
                native.assert_not_called()

    def test_open_error_propagates_without_native_or_close(self):
        with locks([True]) as (folder, entries, bits):
            native = mock.Mock()
            with mock.patch.dict(sys.modules, {"native_metrics": SimpleNamespace(call=native)}):
                with mock.patch.object(os, "open", side_effect=OSError(errno.EIO, "open")):
                    with mock.patch.object(os, "close") as close:
                        with self.assertRaises(OSError) as caught:
                            child_hold.remaining(folder)
                        self.assertEqual(caught.exception.errno, errno.EIO)
                        close.assert_not_called()
            native.assert_not_called()


class ChildPendingTest(unittest.TestCase):
    def pending(self, leases, alive, module):
        folder = Path("private-run")
        with ExitStack() as stack:
            stack.enter_context(mock.patch.dict(sys.modules, {"native_metrics": module}))
            remaining = stack.enter_context(mock.patch.object(
                child_watch, "remaining", return_value=leases))
            groups = stack.enter_context(mock.patch.object(
                child_watch, "groups", return_value=iter((11, 22, 33))))
            exists = stack.enter_context(mock.patch.object(
                child_watch, "group_exists", side_effect=alive))
            result = child_watch.outstanding(folder)
            remaining.assert_called_once_with(folder)
            self.assertIs(type(result), bool)
            return result, groups, exists

    def test_arguments_bounds_and_group_short_circuit(self):
        for leases, alive, live, probes in (
                (1, [], 0, []), (2 ** 63 - 1, [], 0, []),
                (0, [False, False, False], 0, [11, 22, 33]),
                (0, [True], 1, [11]), (0, [False, True], 1, [11, 22])):
            with self.subTest(leases=leases, live=live, probes=probes):
                expected = bool(leases or live)
                native = mock.Mock(return_value=int(expected))
                actual, groups, exists = self.pending(leases, alive, SimpleNamespace(call=native))
                self.assertIs(actual, expected)
                native.assert_called_once_with("ccc_child_pending", leases, live)
                self.assertTrue(all(type(value) is int for value in native.call_args[0][1:]))
                self.assertEqual(exists.call_args_list, [mock.call(pid) for pid in probes])
                if leases:
                    groups.assert_not_called()
                else:
                    groups.assert_called_once_with(Path("private-run"))

    def test_wrong_results_exceptions_and_missing_native_preserve_decision(self):
        for leases, alive, expected in ((1, [], True), (0, [True], True),
                                        (0, [False] * 3, False)):
            modules = [None, SimpleNamespace()]
            for response in (None, -1, 0, 1, 2, True, False, 0.0, 1.0, "1", IntSubclass(1)):
                modules.append(SimpleNamespace(call=mock.Mock(return_value=response)))
            for error in (RuntimeError("native"), OSError("native"), TypeError("native")):
                modules.append(SimpleNamespace(call=mock.Mock(side_effect=error)))
            for module in modules:
                with self.subTest(leases=leases, alive=alive, module=module):
                    actual, _, _ = self.pending(leases, alive, module)
                    self.assertIs(actual, expected)

    def test_non_counts_keep_python_truthiness_without_native(self):
        for leases in (True, False, None, "", "held", 0.0, 1.0, IntSubclass(1),
                       -1, -(2 ** 63), -(2 ** 63) - 1, 2 ** 63):
            with self.subTest(leases=leases):
                native = mock.Mock()
                expected = bool(leases)
                actual, groups, _ = self.pending(leases, [False] * 3, SimpleNamespace(call=native))
                self.assertIs(actual, expected)
                native.assert_not_called()
                self.assertEqual(groups.call_count, int(not expected))

    def test_nonstandard_truthiness_is_evaluated_once(self):
        class Once:
            def __bool__(self):
                self.calls += 1
                if self.calls > 1:
                    raise AssertionError("repeated truth test")
                return False
        leases = Once()
        leases.calls = 0
        native = mock.Mock()
        actual, _, exists = self.pending(leases, [False, True], SimpleNamespace(call=native))
        self.assertIs(actual, True)
        self.assertEqual(leases.calls, 1)
        self.assertEqual(exists.call_count, 2)
        native.assert_not_called()

    def test_observation_errors_propagate_before_native(self):
        for target in ("remaining", "groups", "group_exists"):
            with self.subTest(target=target), ExitStack() as stack:
                native = mock.Mock()
                stack.enter_context(mock.patch.dict(sys.modules, {"native_metrics": SimpleNamespace(call=native)}))
                stack.enter_context(mock.patch.object(child_watch, "remaining", return_value=0))
                stack.enter_context(mock.patch.object(child_watch, "groups", return_value=iter((11,))))
                stack.enter_context(mock.patch.object(child_watch, target, side_effect=OSError(errno.EIO, target)))
                with self.assertRaises(OSError):
                    child_watch.outstanding(Path("private-run"))
                native.assert_not_called()

    def test_release_after_probe_keeps_observed_pending_snapshot(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            with child_hold.lease(folder) as fd:
                def release(name, *args):
                    if name == "ccc_child_count":
                        fcntl.flock(fd, fcntl.LOCK_UN)
                    return 0
                native = mock.Mock(side_effect=release)
                with mock.patch.object(child_watch, "remaining", child_hold.remaining):
                    with mock.patch.dict(sys.modules, {"native_metrics": SimpleNamespace(call=native)}):
                        with mock.patch.object(child_watch, "groups") as groups:
                            self.assertIs(child_watch.outstanding(folder), True)
                            groups.assert_not_called()
                        self.assertEqual(native.call_args_list, [
                            mock.call("ccc_child_count", 1, 1), mock.call("ccc_child_pending", 1, 0)])
                        self.assertEqual(child_hold.remaining(folder), 0)
