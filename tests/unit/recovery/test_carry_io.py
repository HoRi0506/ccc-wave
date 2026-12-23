"""Pair carry selection and event encoding, with or without the native library."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
# Appended, so an already configured path and the standard library take priority.
for _folder in sorted({str(p.parent) for p in (ROOT/'wave').rglob('*.py')}):
    if _folder not in sys.path:
        sys.path.append(_folder)

import carry_io
from approved_attempt import approved_turn, encode
from carry_io import selection
from dependencies import schedule

EVENTS = [
    ['work', 0, 'verified'],
    ['review', 0, 'verified'],
    ['review', 0, 'revise'],
    ['work', 1, 'verified'],
    ['review', 1, 'verified'],
    ['work', 0, 'failed'],
    ['work', 0, 'pending'],
    ['work', 1, 'failed'],
    ['work', 0, 'anchor'],
    ['work', 1, 'anchor'],
]


def row(stage, lane, turn, status):
    return [stage, lane, turn, status, 'sol', 'high']


def approved(lane):
    return [row('work', lane, 0, 'verified'), row('review', lane, 0, 'verified')]


def failed(lane):
    return [row('work', lane, 0, 'failed')]


def with_odyssey():
    """One approved and one failed lane after a typed row that is not a lane event."""
    return [['odyssey', 0, 0, 'verified', 'opus', 'high']] + approved(1) + failed(2)


def reusable(rows):
    """Return the carried lanes; a ValueError or empty selection carries none."""
    try:
        chosen = selection(None, rows, 2)
    except ValueError:
        return ()
    return chosen[0] if chosen else ()


class PairSelectionTest(unittest.TestCase):
    def test_pair_without_assignment_is_one_group(self):
        self.assertEqual(schedule(None, 2), [[1, 2]])

    def test_approved_lane_is_carried_and_failed_lane_is_retried(self):
        self.assertEqual(selection(None, approved(1) + failed(2), 2), ((1,), {2}))

    def test_two_approvals_are_rejected(self):
        self.assertFalse(reusable(approved(1) + approved(2)))

    def test_two_failures_carry_nothing(self):
        self.assertFalse(reusable(failed(1) + failed(2)))


class OdysseyRowSelectionTest(unittest.TestCase):
    def assert_native_call(self, call):
        call.assert_called_once_with('ccc_retry_plan', 2, 3, 0, 0x60021, 0, 0, 659)

    def test_odyssey_row_is_ignored_by_native_plan(self):
        with patch.object(carry_io, 'call', return_value=0x201) as call:
            self.assertEqual(selection(None, with_odyssey(), 2), ((1,), {2}))
        self.assert_native_call(call)

    def test_malformed_native_response_rejects_carry(self):
        with patch.object(carry_io, 'call', return_value=True) as call:
            self.assertEqual(selection(None, with_odyssey(), 2), ((), set()))
        self.assert_native_call(call)

    def test_native_runtime_error_rejects_carry(self):
        with patch.object(carry_io, 'call', side_effect=RuntimeError('native')) as call:
            self.assertEqual(selection(None, with_odyssey(), 2), ((), set()))
        self.assert_native_call(call)

    def test_unavailable_native_plan_uses_legacy_selection(self):
        for response in (None, -1):
            with self.subTest(response=response):
                with patch.object(carry_io, 'call', return_value=response) as call:
                    self.assertEqual(selection(None, with_odyssey(), 2), ((1,), {2}))
                self.assertIn(
                    ('ccc_retry_plan', 2, 3, 0, 0x60021, 0, 0, 659),
                    [item.args for item in call.call_args_list])


class EncodeTest(unittest.TestCase):
    def test_every_event_has_its_stable_code(self):
        for code, step in enumerate(EVENTS, 1):
            with self.subTest(step=step):
                self.assertEqual(encode([step]), (code, 0, 0, 0))

    def test_settled_histories_exclude_retry_events(self):
        for code, step in enumerate(EVENTS, 1):
            with self.subTest(step=step):
                expected = (code, 0, 0, 0) if code <= 6 else None
                self.assertEqual(encode([step], retry=False), expected)

    def test_length_bounds(self):
        self.assertIsNone(encode([]))
        self.assertEqual(encode([EVENTS[i] for i in (0, 2, 3, 4)]), (1, 3, 4, 5))
        self.assertIsNone(encode([EVENTS[0]] * 5))

    def test_inexact_input_is_rejected(self):
        class Text(str):
            pass

        for steps in (None, (EVENTS[0],), [tuple(EVENTS[0])], [[]],
                      [['work', False, 'verified']], [['work', 0.0, 'verified']],
                      [[Text('work'), 0, 'verified']], [['work', 0, Text('verified')]],
                      [['work', 0]], [['work', 0, 'verified', 'sol']],
                      [['work', 2, 'verified']], [['work', 0, 'unknown']],
                      [['work', 0, []]], [EVENTS[0], None]):
            with self.subTest(steps=steps):
                self.assertIsNone(encode(steps))

    def test_input_is_not_mutated(self):
        steps = [list(EVENTS[0]), list(EVENTS[1])]
        encode(steps)
        self.assertEqual(steps, EVENTS[:2])

    def test_approved_turn_uses_settled_histories(self):
        for indexes, expected in (((0, 1), 0), ((0, 2, 3, 4), 1), ((5, 3, 4), 1),
                                  ((0,), None), ((5,), None), ((6,), None),
                                  ((0, 2, 7), None)):
            with self.subTest(indexes=indexes):
                self.assertEqual(approved_turn([EVENTS[i] for i in indexes]), expected)


if __name__ == '__main__':
    unittest.main()
