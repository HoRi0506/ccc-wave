"""Mocked native/legacy parity without loading a library or polling the OS."""

import unittest
from unittest.mock import Mock, call, patch

import linux_poll
import native_metrics


def _role(fd, mask, directory, owner, known):
    if mask <= 0 or mask & ~25:
        return 0
    if fd == directory:
        return 1 if mask == 1 else 0
    if fd == owner:
        return 2
    return 3 if known else 0


def _outcome(events, directory, owner, processes):
    try:
        return "value", linux_poll.classify(events, directory, owner, processes)
    except Exception as error:
        return type(error), str(error)


class NativePollTests(unittest.TestCase):
    def setUp(self):
        dispatch = patch.object(
            native_metrics, "call", side_effect=AssertionError("scalar dispatch")
        )
        dispatch.start()
        self.addCleanup(dispatch.stop)

    def assert_parity(self, args, functions):
        with patch.object(native_metrics, "_load", return_value={}):
            expected = _outcome(*args)
        with patch.object(native_metrics, "_load", return_value=functions):
            self.assertEqual(_outcome(*args), expected)
        return expected

    def test_order_duplicates_overlap_and_direct_calls(self):
        events = [(2, 1), (4, 8), (5, 25), (4, 16), (2, 1)]
        processes = {2: "shadow", 4: 40, 5: 50}
        original = events[:], processes.copy()
        fn = Mock(side_effect=_role)
        self.assertEqual(
            self.assert_parity((events, 2, None, processes), {"ccc_poll_event": fn}),
            ("value", (True, [40, 50, 40])),
        )
        self.assertEqual(fn.call_args_list, [
            call(2, 1, 2, -1, 1), call(4, 8, 2, -1, 1),
            call(5, 25, 2, -1, 1), call(4, 16, 2, -1, 1),
            call(2, 1, 2, -1, 1),
        ])
        self.assertEqual((events, processes), original)

    def test_masks_boundaries_and_absent_roles(self):
        for fd in (0, 2 ** 31 - 1):
            for mask in (1, 8, 9, 16, 17, 24, 25):
                with self.subTest(fd=fd, mask=mask):
                    fn = Mock(side_effect=_role)
                    args = ([(fd, mask)], None, None, {fd: "pid"})
                    self.assertEqual(
                        self.assert_parity(args, {"ccc_poll_event": fn}),
                        ("value", (False, ["pid"])),
                    )
                    fn.assert_called_once_with(fd, mask, -1, -1, 1)

    def test_owner_overlap_and_event_order(self):
        for events in ([(3, 8), (4, 1)], [(4, 1), (3, 25), (4, 16)]):
            fn = Mock(side_effect=_role)
            args = (events, 2, 3, {3: "shadow", 4: "pid"})
            self.assertEqual(
                self.assert_parity(args, {"ccc_poll_event": fn}),
                (BrokenPipeError, "owner fd closed"),
            )
            self.assertEqual(fn.call_count, len(events))
        fn = Mock(side_effect=_role)
        self.assert_parity(([(2, 1)], 2, None, {}), {"ccc_poll_event": fn})
        fn.assert_called_once_with(2, 1, 2, -1, 0)

    def test_whole_list_errors_precede_owner(self):
        cases = [
            ([(3, 1), (9, 1)], 2, 3, "unknown fd"),
            ([(3, 1), (2, 8)], 2, 3, "directory accepts only POLLIN"),
            ([(3, 1), (4, 0)], 2, 3, "invalid poll mask"),
            ([(3, 1), (4, 2)], 2, 3, "invalid poll mask"),
            ([(3, 1), (4, True)], 2, 3, "fd and mask must be integers"),
            ([(3, 1), [4, 1]], 2, 3, "event must be an (fd, mask) tuple"),
            ([(3, 1)], 3, 3, "directory and owner must be distinct"),
        ]
        for events, directory, owner, message in cases:
            with self.subTest(events=events, directory=directory):
                with patch.object(native_metrics, "_load") as load:
                    self.assertEqual(
                        _outcome(events, directory, owner, {4: "pid"}),
                        (ValueError, message),
                    )
                    load.assert_not_called()

    def test_plausible_roles_must_match_priority_and_membership(self):
        cases = [
            (([(2, 1)], 2, None, {2: "shadow"}), 3),
            (([(2, 1)], 2, None, {}), 2),
            (([(3, 8)], None, 3, {3: "shadow"}), 3),
            (([(3, 1)], None, 3, {}), 1),
            (([(4, 1)], None, None, {4: "pid"}), 1),
            (([(4, 8)], None, None, {4: "pid"}), 2),
        ]
        for args, result in cases:
            with self.subTest(args=args, result=result):
                fn = Mock(return_value=result)
                self.assert_parity(args, {"ccc_poll_event": fn})
                fn.assert_called_once()

    def test_missing_bad_or_raising_exports_fall_back(self):
        args = ([(4, 1), (4, 8)], None, None, {4: "pid"})
        for functions in (None, {}, {"ccc_poll_event": None},
                          {"ccc_poll_event": 7}, ["not a mapping"]):
            with self.subTest(functions=functions):
                self.assert_parity(args, functions)
        for result in (0, -1, 4, True, 3.0, "3", None, 2 ** 80):
            with self.subTest(result=result):
                fn = Mock(return_value=result)
                self.assert_parity(args, {"ccc_poll_event": fn})
        for error in (RuntimeError("failed"), TypeError("bad signature")):
            fn = Mock(side_effect=error)
            self.assert_parity(args, {"ccc_poll_event": fn})
        with patch.object(native_metrics, "_load", side_effect=RuntimeError):
            self.assertEqual(_outcome(*args), ("value", (False, ["pid", "pid"])))

    def test_late_native_failure_preserves_owner_and_duplicates(self):
        for events, owner in (([(4, 1), (4, 8)], None),
                              ([(3, 1), (4, 8)], 3)):
            args = (events, None, owner, {4: "pid"})
            fn = Mock(side_effect=[_role(*(
                events[0][0], events[0][1], -1,
                -1 if owner is None else owner, int(events[0][0] == 4),
            )), RuntimeError("late failure")])
            self.assert_parity(args, {"ccc_poll_event": fn})
            self.assertEqual(fn.call_count, 2)

    def test_unusual_inputs_keep_legacy_without_loading(self):
        class Int(int):
            pass

        class List(list):
            pass

        class Tuple(tuple):
            pass

        class Dict(dict):
            pass

        cases = [
            (List([(4, 1)]), None, None, {4: "pid"}),
            ([Tuple((4, 1))], None, None, {4: "pid"}),
            ([(4, 1)], None, None, Dict({4: "pid"})),
            ([(Int(4), 1)], None, None, {4: "pid"}),
            ([(4, Int(1))], None, None, {4: "pid"}),
            ([(4, 1)], Int(2), None, {4: "pid"}),
            ([(4, 1)], None, Int(3), {4: "pid"}),
            ([(4, 1)], None, None, {Int(4): "pid"}),
            ([(1, 1)], None, None, {True: "pid"}),
            ([(4, 1)], None, None, {4: "pid", "other": "unused"}),
            ([(-1, 1)], None, None, {-1: "pid"}),
            ([(2 ** 80, 1)], None, None, {2 ** 80: "pid"}),
            ([(4, 1)], -1, None, {4: "pid"}),
            ([(4, 1)], None, -1, {4: "pid"}),
            ([(4, 1)], 2 ** 80, None, {4: "pid"}),
            ([(4, 1)], None, 2 ** 80, {4: "pid"}),
        ]
        for args in cases:
            with self.subTest(args=args):
                with patch.object(native_metrics, "_load") as load:
                    self.assertEqual(_outcome(*args), ("value", (False, ["pid"])))
                    load.assert_not_called()

    def test_invalid_types_and_huge_masks_never_reach_ctypes(self):
        cases = [
            ([], None, None, {}, "events must be a nonempty list"),
            ([(4, 1)], True, None, {}, "directory must be an integer fd or None"),
            ([(4, 1)], None, False, {}, "owner must be an integer fd or None"),
            ([(True, 1)], None, None, {}, "fd and mask must be integers"),
            ([(4, 2 ** 80)], None, None, {4: "pid"}, "invalid poll mask"),
        ]
        for events, directory, owner, processes, message in cases:
            with self.subTest(message=message):
                with patch.object(native_metrics, "_load") as load:
                    self.assertEqual(
                        _outcome(events, directory, owner, processes),
                        (ValueError, message),
                    )
                    load.assert_not_called()
