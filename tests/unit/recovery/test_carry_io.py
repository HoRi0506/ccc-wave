"""Pair carry selection, interrupted dispatch and event encoding."""
from contextlib import ExitStack, contextmanager
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[3]
# Appended, so an already configured path and the standard library take priority.
for _folder in [*sorted({str(p.parent) for p in (ROOT/'wave').rglob('*.py')}),
                str(ROOT/'tests'/'oracle')]:
    if _folder not in sys.path:
        sys.path.append(_folder)

import carry_io
import pending_carry
import plan
import reuse_rule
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


@contextmanager
def native_response(value):
    """Replace the shared native entry point wherever the carry modules bind it."""
    real, fake = carry_io.call, Mock(return_value=value)
    with ExitStack() as stack:
        for module in (carry_io, pending_carry, sys.modules[real.__module__]):
            if vars(module).get('call') is real:
                stack.enter_context(patch.object(module, 'call', fake))
        yield fake


class PairSelectionTest(unittest.TestCase):
    def test_pair_without_assignment_is_one_group(self):
        self.assertEqual(schedule(None, 2), [[1, 2]])

    def test_approved_lane_is_carried_and_failed_lane_is_retried(self):
        self.assertEqual(selection(None, approved(1) + failed(2), 2), ((1,), {2}))

    def test_two_approvals_are_rejected(self):
        self.assertFalse(reusable(approved(1) + approved(2)))

    def test_two_failures_carry_nothing(self):
        self.assertFalse(reusable(failed(1) + failed(2)))


class OracleParityTest(unittest.TestCase):
    """Compiled native selection agrees with the retired Python rule."""

    def test_selection_matches_legacy_oracle(self):
        for name, rows, lane in (
                ('first lane approved', approved(1) + failed(2), 1),
                ('second lane approved', failed(1) + approved(2), 2),
                ('first lane approved, reversed rows', failed(2) + approved(1), 1),
                ('second lane approved, reversed rows', approved(2) + failed(1), 2),
                ('typed row ignored', with_odyssey(), 1),
                ('both lanes failed', failed(1) + failed(2), None),
                ('both lanes failed, reversed rows', failed(2) + failed(1), None)):
            with self.subTest(name=name):
                expected = () if lane is None else (lane,)
                legacy = reuse_rule.select_lane(rows, [[1, 2]])
                self.assertEqual((legacy,) if legacy else (), expected)
                self.assertEqual(tuple(reusable(rows)), expected)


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
        """The legacy result lives on in the oracle; production now rejects carry."""
        self.assertEqual(reuse_rule.select_lane(with_odyssey(), [[1, 2]]), 1)
        for response in (None, -1):
            with self.subTest(response=response):
                with patch.object(carry_io, 'call', return_value=response) as call:
                    self.assertEqual(selection(None, with_odyssey(), 2), ((), set()))
                self.assertIn(
                    ('ccc_retry_plan', 2, 3, 0, 0x60021, 0, 0, 659),
                    [item.args for item in call.call_args_list])


class InterruptedDispatchTest(unittest.TestCase):
    """One lane is approved and its peer was never dispatched before interruption."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name).resolve()
        self.old = dict(execution_order=[1, 2])
        self.mark()

    def mark(self, **changes):
        marker = dict(head=plan.digest(self.old), phase='go')
        marker.update(changes)
        (self.folder/'interrupted.json').write_text(json.dumps(marker), encoding='utf-8')

    def carried(self, lane=1, pending=True):
        calls = 3
        rows = with_odyssey()[:1] + approved(lane)
        rows += [row('work', 3 - lane, 0, 'pending')] if pending else []
        frame = dict(revision=1, calls=calls, rows=rows,
                     pulse=dict(interruption=1, call_counts=[calls]*3))
        return carry_io.approved_before_dispatch(self.folder, self.old, frame, [[1, 2]])

    def test_approved_lane_is_carried_when_peer_is_pending(self):
        for lane in (1, 2):
            with self.subTest(lane=lane):
                self.assertEqual(self.carried(lane), lane)

    def test_missing_pending_row_rejects_carry(self):
        for lane in (1, 2):
            with self.subTest(lane=lane):
                self.assertIsNone(self.carried(lane, pending=False))

    def test_peer_file_presence_blocks_carry(self):
        for lane, peer in ((1, 2), (2, 1)):
            for name in ('work-%d.json', 'work-%d-repair.json',
                         'review-%d.json', 'review-%d-repair.json'):
                path = self.folder/(name % peer)
                with self.subTest(lane=lane, path=path.name):
                    self.assertEqual(self.carried(lane), lane)
                    path.write_bytes(b'')
                    try:
                        self.assertIsNone(self.carried(lane))
                    finally:
                        path.unlink()

    def test_wrong_marker_rejects_carry(self):
        self.assertEqual(self.carried(), 1)
        for changes in (dict(head=plan.digest(dict(execution_order=[2, 1]))),
                        dict(phase='stop')):
            with self.subTest(changes=changes):
                self.mark(**changes)
                self.assertIsNone(self.carried())

    def test_unavailable_native_rejects_carry(self):
        self.assertEqual(self.carried(), 1)
        for response in (None, -1):
            with self.subTest(response=response):
                with native_response(response) as call:
                    self.assertIsNone(self.carried())
                self.assertIn(
                    ('ccc_retry_plan', 2, 3, 0, 0x70021, 0, 0, 661),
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
