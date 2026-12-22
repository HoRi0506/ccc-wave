"""Batch packing, independent result validation, and legacy fallback behavior."""

import sys
import unittest
from contextlib import ExitStack, contextmanager
from types import SimpleNamespace
from unittest.mock import Mock, patch

import approved_attempt
import retry_lanes
import reuse


def _states():
    return {1: [['work', 0, 'verified'], ['review', 0, 'verified']],
            2: [['work', 0, 'pending']],
            3: [['work', 0, 'failed']]}


def _rows(states):
    return [(stage, lane, turn, status)
            for lane, steps in states.items() for stage, turn, status in steps]


def _approval(steps):
    if steps == [['work', 0, 'verified'], ['review', 0, 'verified']]:
        return 0
    if steps in ([['work', 0, 'verified'], ['review', 0, 'revise'],
                  ['work', 1, 'verified'], ['review', 1, 'verified']],
                 [['work', 0, 'failed'], ['work', 1, 'verified'],
                  ['review', 1, 'verified']]):
        return 1
    return None


@contextmanager
def _selection(deps=None):
    if deps is None:
        deps = {1: [], 2: [], 3: []}
    turn = Mock(side_effect=_approval)
    reusable = Mock(side_effect=lambda graph, good, bad: tuple(sorted(good)))
    modules = {
        'handoff': SimpleNamespace(predecessors=lambda nodes: deps),
        'multi_reuse': SimpleNamespace(reusable=reusable),
        'approved_attempt': SimpleNamespace(approved_turn=turn),
    }
    with ExitStack() as stack:
        stack.enter_context(patch.dict(sys.modules, modules))
        stack.enter_context(patch.object(reuse, 'schedule', return_value=()))
        native = stack.enter_context(patch.object(retry_lanes, 'call', return_value=0x401))
        yield native, turn, reusable


_RECORD = {'draft': {'table': {'nodes': []}}}


class RetryLanesTests(unittest.TestCase):
    def test_native_packing_and_no_mutation(self):
        states = _states()
        with patch.object(retry_lanes, 'call', return_value=0x401) as native:
            self.assertEqual(retry_lanes.classify(states, 3), ({1}, {3}))
        native.assert_called_once_with('ccc_retry_lanes', 3, 0x70021, 6, 0, 0)
        self.assertEqual(states, _states())

    def test_mixed_eight_lanes_and_repaired_approvals(self):
        states = _states()
        states[2] = [['work', 0, 'verified'], ['review', 0, 'revise'],
                     ['work', 1, 'verified'], ['review', 1, 'verified']]
        states[3] = [['work', 0, 'failed'], ['work', 1, 'verified'],
                     ['review', 1, 'verified']]
        states.update({4: [['work', 0, 'pending']], 5: [['work', 0, 'failed']],
                       6: [['work', 1, 'anchor']],
                       7: [['work', 0, 'verified'], ['review', 0, 'revise']],
                       8: [['work', 1, 'failed']]})
        with patch.object(retry_lanes, 'call', return_value=0xF007) as native:
            self.assertEqual(retry_lanes.classify(states, 8), ({1, 2, 3}, {5, 6, 7, 8}))
        native.assert_called_once_with('ccc_retry_lanes', 8, 0x54310021,
                                       0x70546, 0xA0006, 0x80031)

    def test_unsigned_words_and_all_pending(self):
        states = {lane: [['work', 1, 'anchor'] for _ in range(4)]
                  for lane in range(1, 9)}
        with patch.object(retry_lanes, 'call', return_value=0xFF00) as native:
            self.assertEqual(retry_lanes.classify(states, 8), (set(), set(range(1, 9))))
        native.assert_called_once_with('ccc_retry_lanes', 8, *([0xAAAAAAAA] * 4))
        for count in range(3, 9):
            pending = {lane: [['work', 0, 'pending']] for lane in range(1, count + 1)}
            with patch.object(retry_lanes, 'call', return_value=0):
                self.assertEqual(retry_lanes.classify(pending, count), (set(), set()))

    def test_reference_native_parity(self):
        cases = [
            (_states()[1], ({1, 3}, set())),
            ([['work', 0, 'verified'], ['review', 0, 'revise'],
              ['work', 1, 'verified'], ['review', 1, 'verified']], ({1, 3}, set())),
            ([['work', 0, 'failed'], ['work', 1, 'verified'],
              ['review', 1, 'verified']], ({1, 3}, set())),
            ([['work', 0, 'pending']], ({1}, set())),
            ([['work', 0, 'anchor']], ({1}, {3})),
            ([['work', 1, 'anchor']], ({1}, {3})),
            ([['work', 1, 'failed']], ({1}, {3})),
            ([['work', 0, 'pending'], ['work', 0, 'failed']], ({1}, {3})),
            ([['work', 1, 'verified'], ['work', 1, 'anchor']], ({1}, {3})),
            ([['work', 0, 'verified'], ['review', 0, 'revise']], ({1}, {3})),
            ([], None),
            ([['work', 0, 'verified']], None),
            ([['work', 0, 'pending']] * 2, None),
            ([['work', 0, 'verified'], ['review', 0, 'verified'],
              ['work', 0, 'failed']], None),
        ]
        with patch.object(approved_attempt, '_native_call', None):
            for steps, expected in cases:
                states = _states()
                states[3] = steps
                self.assertEqual(retry_lanes.reference(states), expected)
                mask = 0 if expected is None else sum(
                    1 << (lane - 1 + 8 * group)
                    for group, lanes in enumerate(expected) for lane in lanes)
                with patch.object(retry_lanes, 'call', return_value=mask) as native:
                    self.assertEqual(retry_lanes.classify(states, 3), expected)
                    if expected is None:
                        native.assert_not_called()

    def test_complete_exact_output_is_required(self):
        class Integer(int):
            pass

        class Foreign:
            def __eq__(self, other):
                raise AssertionError('foreign equality must not run')

        for result in (None, -1, True, 1025.0, Integer(0x401), Foreign(),
                       0, 0x402, 0x501, 0x801, 0x10401, 1 << 63):
            with self.subTest(result=type(result).__name__):
                with patch.object(retry_lanes, 'call', return_value=result):
                    self.assertIsNone(retry_lanes.classify(_states(), 3))
        for error in (RuntimeError('native'), TypeError('native'), OverflowError('native')):
            with patch.object(retry_lanes, 'call', side_effect=error):
                self.assertIsNone(retry_lanes.classify(_states(), 3))
        with patch.object(retry_lanes, 'call', None):
            self.assertIsNone(retry_lanes.classify(_states(), 3))

    def test_invalid_shapes_and_counts_skip_native(self):
        class Mapping(dict):
            pass

        invalid = [{}, {1: [], 2: [], 4: []}, {True: [], 2: [], 3: []},
                   {1.0: [], 2: [], 3: []}, {'1': [], 2: [], 3: []},
                   Mapping(_states())]
        for steps in ([], [['work', 0, 'anchor']] * 5, [('work', 0, 'failed')],
                      [['work', 0]], [['work', 0, 'failed', 1]],
                      [['work', True, 'failed']], [['work', 0.0, 'failed']],
                      [['work', 0, []]], [['unknown', 0, 'failed']],
                      [['work', 0, 'revise']], [['review', 1, 'revise']],
                      [['work', 0, 'verified']], [['work', 0, 'pending']] * 2,
                      [['work', 0, 'verified'], ['review', 0, 'verified'],
                       ['work', 0, 'failed']]):
            states = _states()
            states[3] = steps
            invalid.append(states)
        states = _states()
        states[3] = tuple(states[3])
        invalid.append(states)
        with patch.object(retry_lanes, 'call') as native:
            for states in invalid:
                self.assertIsNone(retry_lanes.classify(states, 3))
            for count in (-1, 0, 2, 9, True, 3.0):
                self.assertIsNone(retry_lanes.classify(_states(), count))
            native.assert_not_called()

    def test_selection_uses_batch_and_existing_reusable(self):
        deps = {1: [], 2: [], 3: [1]}
        with _selection(deps) as (native, turn, reusable):
            self.assertEqual(reuse.selection(_RECORD, _rows(_states()), 3), ((1,), {3}))
            native.assert_called_once_with('ccc_retry_lanes', 3, 0x70021, 6, 0, 0)
            self.assertEqual(turn.call_count, 2)
            reusable.assert_called_once_with(deps, {1}, {3})

    def test_reference_errors_propagate(self):
        with _selection() as (native, turn, reusable):
            turn.side_effect = RuntimeError('approval')
            with self.assertRaisesRegex(RuntimeError, 'approval'):
                retry_lanes.classify(_states(), 3)
            with self.assertRaisesRegex(RuntimeError, 'approval'):
                reuse.selection(_RECORD, _rows(_states()), 3)
            native.assert_not_called()

    def test_selection_native_failures_use_shared_reference(self):
        for result in (None, -1, True, 0x402, 0x10401):
            with _selection() as (native, turn, reusable):
                native.return_value = result
                self.assertEqual(reuse.selection(_RECORD, _rows(_states()), 3), ((1,), {3}))
                self.assertEqual(turn.call_count, 4)
                reusable.assert_called_once()
        with _selection() as (native, turn, reusable):
            native.side_effect = RuntimeError('native')
            self.assertEqual(reuse.selection(_RECORD, _rows(_states()), 3), ((1,), {3}))
            self.assertEqual(turn.call_count, 4)

    def test_custom_and_unknown_observations_preserve_equality(self):
        class Text(str):
            __hash__ = None

        custom = _states()
        custom[1][0][2] = Text('verified')
        unknown = _states()
        unknown[3] = [['work', 0, 'verified'], ['review', 1, 'revise']]
        for states in (custom, unknown):
            with _selection() as (native, turn, reusable):
                self.assertEqual(reuse.selection(_RECORD, _rows(states), 3), ((1,), {3}))
                native.assert_not_called()
                self.assertEqual(turn.call_count, 2)

    def test_custom_lane_and_noncontiguous_keys_use_old_loop(self):
        class Integer(int):
            pass

        class Mapping(dict):
            pass

        for lane in (True, Integer(1)):
            rows = _rows(_states())
            stage, _, turn, status = rows[0]
            rows[0] = (stage, lane, turn, status)
            with _selection() as (native, scalar, reusable):
                self.assertEqual(reuse.selection(_RECORD, rows, 3), ((1,), {3}))
                native.assert_not_called()
        for deps in ({1: [], 2: [], 4: []}, Mapping({1: [], 2: [], 3: []})):
            states = dict(zip(deps, _states().values()))
            with _selection(deps) as (native, turn, reusable):
                self.assertEqual(reuse.selection(_RECORD, _rows(states), 3),
                                 ((1,), {max(deps)}))
                native.assert_not_called()

    def test_legacy_rejection_and_two_lane_selection(self):
        states = _states()
        states[3] = [['work', 0, 'verified']]
        with _selection() as (native, turn, reusable):
            self.assertEqual(reuse.selection(_RECORD, _rows(states), 3), ((), set()))
            native.assert_not_called()
            reusable.assert_not_called()
        with _selection() as (native, turn, reusable):
            with patch.object(reuse, 'select_lane', return_value=1):
                self.assertEqual(reuse.selection(_RECORD, [], 2), ((1,), {2}))
            native.assert_not_called()
            turn.assert_not_called()
