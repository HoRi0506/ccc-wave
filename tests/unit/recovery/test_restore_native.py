"""Regression tests for guarded staging restores and recovered queue selection."""
import sys
import tempfile
import types
import unittest
from contextlib import contextmanager, nullcontext
from pathlib import Path
from unittest.mock import Mock, call, patch

import queue_handoff

KEYS = [format(number, '064x') for number in range(1, 10)]
HEAD = 'f' * 64


class IntSubclass(int):
    pass


class StrSubclass(str):
    pass


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(record):
    return HEAD if 'previous_head' in record else record['key']


class RestoreNativeTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        (self.folder/'result.json').write_text('{}', encoding='utf-8')

    @contextmanager
    def restoring(self, native=None):
        mocks = types.SimpleNamespace(
            lease=Mock(side_effect=lambda *args: nullcontext()),
            remember=Mock(), store=Mock())
        with patch.object(queue_handoff, '_native_call', native), \
                patch.object(queue_handoff, 'digest', digest), \
                patch.object(queue_handoff, 'require', require), \
                patch.object(queue_handoff, 'lease', mocks.lease), \
                patch.object(queue_handoff, 'remember', mocks.remember), \
                patch.object(queue_handoff, 'store', mocks.store):
            yield mocks

    @contextmanager
    def dispatching(self, order, pending, native=None):
        remaining = [key for key in order if key in pending]
        key = remaining[0] if remaining else KEYS[0]
        child = {'key': key, 'assignment': {
            'source': 'source', 'draft': {'sha256': 'draft-hash'}}}
        snap = {'queue_order': order, 'automatic_recovery': True,
                'previous_head': 'previous'}
        packet = {'generation': 'generation', 'child': child, 'origin': 'previous'}
        flow = types.SimpleNamespace(
            bound=Mock(return_value=(snap, None)),
            ready=Mock(return_value={'run': str(self.folder/'child'), 'head': 'child-head'}),
            go=Mock(return_value={'state': 'dispatched'}))
        extensions = types.SimpleNamespace(completed=Mock())
        candidate = Mock(return_value='generation')
        with patch.dict(sys.modules, {'flow': flow, 'extensions': extensions}), \
                patch.object(queue_handoff, '_native_call', native), \
                patch.object(queue_handoff, 'digest', digest), \
                patch.object(queue_handoff, 'require', require), \
                patch.object(queue_handoff, 'locked', Mock(side_effect=lambda *a: nullcontext())), \
                patch.object(queue_handoff, 'index', Mock(return_value=(0, pending))), \
                patch.object(queue_handoff, 'load', Mock(return_value=packet)), \
                patch.object(queue_handoff, 'candidate', candidate):
            yield types.SimpleNamespace(flow=flow, candidate=candidate,
                                        packet=packet, snap=snap, completed=extensions.completed)

    def test_complete_restore_at_minimum_and_maximum_width(self):
        for width in (1, 8):
            order = KEYS[:width]
            children = [{'key': key} for key in order]
            snapshot = {'queue_order': order, 'previous_head': 'previous'}
            native = Mock(return_value=1)
            with self.subTest(width=width), self.restoring(native) as mocks:
                events = []
                mocks.remember.side_effect = lambda *args: events.append('remember')
                mocks.store.side_effect = lambda *args: events.append('store')
                queue_handoff.restore(self.folder, snapshot, children)
                native.assert_called_once_with('ccc_restore_guard', width, width, 1)
                self.assertEqual(mocks.lease.call_args_list, [
                    call(self.folder, key, HEAD, [], False) for key in order])
                self.assertEqual(mocks.remember.call_args_list, [
                    call(self.folder, key, child, 'previous')
                    for key, child in zip(order, children)])
                mocks.store.assert_called_once_with(self.folder, 0, order)
                self.assertEqual(events, ['remember'] * width + ['store'])

    def test_incomplete_reversed_extra_duplicate_and_invalid_restores_fail_before_writes(self):
        cases = [
            (KEYS[:2], KEYS[:1]), (KEYS[:2], KEYS[1::-1]),
            (KEYS[:1], KEYS[:2]), (KEYS[:2], [KEYS[0], KEYS[0]]),
            ([KEYS[0], KEYS[0]], [KEYS[0], KEYS[0]]),
            ([], []), (KEYS[:9], KEYS[:9]), (tuple(KEYS[:1]), KEYS[:1]),
            (['G' * 64], ['G' * 64]), ([StrSubclass(KEYS[0])], KEYS[:1]),
            (None, KEYS[:1]),
        ]
        for order, child_keys in cases:
            snapshot = {'previous_head': 'previous'}
            if order is not None:
                snapshot['queue_order'] = order
            with self.subTest(order=order, children=child_keys), \
                    self.restoring(Mock(return_value=1)) as mocks:
                with self.assertRaisesRegex(ValueError, 'queue restore mismatch'):
                    queue_handoff.restore(self.folder, snapshot,
                                          [{'key': key} for key in child_keys])
                mocks.lease.assert_not_called()
                mocks.remember.assert_not_called()
                mocks.store.assert_not_called()

    def test_intermediate_lease_entry_failure_never_publishes_queue(self):
        @contextmanager
        def broken_lease():
            raise OSError('lease failed')
            yield
        snapshot = {'queue_order': KEYS[:2], 'previous_head': 'previous'}
        with self.restoring(Mock(return_value=1)) as mocks:
            mocks.lease.side_effect = [nullcontext(), broken_lease()]
            with self.assertRaisesRegex(OSError, 'lease failed'):
                queue_handoff.restore(self.folder, snapshot,
                                      [{'key': key} for key in KEYS[:2]])
            self.assertEqual(mocks.lease.call_count, 2)
            mocks.remember.assert_called_once()
            mocks.store.assert_not_called()

    def test_optional_native_result_always_agrees_with_exact_python_int(self):
        answers = (None, True, False, 0.0, 1.0, '1', IntSubclass(1), -1, 0, 1, 9)
        for expected in (0, 1, 4):
            for answer in answers:
                with self.subTest(expected=expected, answer=answer, kind=type(answer)), \
                        patch.object(queue_handoff, '_native_call', Mock(return_value=answer)):
                    result = queue_handoff._checked_native('symbol', expected, 8, 0)
                    self.assertEqual(result, expected)
                    self.assertIs(type(result), int)
        for native in (None, Mock(side_effect=RuntimeError('failed')),
                       Mock(side_effect=OSError('failed')),
                       Mock(side_effect=AttributeError('missing symbol'))):
            with patch.object(queue_handoff, '_native_call', native):
                self.assertEqual(queue_handoff._checked_native('symbol', 4, 8, 8), 4)

    def test_restore_native_failures_keep_successful_python_restore(self):
        snapshot = {'queue_order': KEYS[:1], 'previous_head': 'previous'}
        for native in (None, Mock(return_value=0), Mock(return_value=True),
                       Mock(side_effect=RuntimeError('failed'))):
            with self.subTest(native=native), self.restoring(native) as mocks:
                queue_handoff.restore(self.folder, snapshot, [{'key': KEYS[0]}])
                mocks.store.assert_called_once_with(self.folder, 0, KEYS[:1])

    def test_all_remaining_masks_and_drain(self):
        for width in (1, 4, 8):
            order = KEYS[:width]
            for mask in range(1 << width):
                pending = [key for position, key in enumerate(order) if mask & (1 << position)]
                expected = next((i + 1 for i in range(width) if mask & (1 << i)), 0)
                native = Mock(return_value=expected)
                with self.subTest(width=width, mask=mask), \
                        self.dispatching(order, pending, native) as mocks:
                    result = queue_handoff.dispatch_next(self.folder, HEAD)
                    native.assert_called_once_with('ccc_queue_next', width, mask)
                    mocks.completed.assert_called_once_with(self.folder, HEAD)
                    if not pending:
                        self.assertEqual(result, {'state': 'drained'})
                        mocks.candidate.assert_not_called()
                        mocks.flow.ready.assert_not_called()
                        mocks.flow.go.assert_not_called()
                    else:
                        self.assertEqual(result['state'], 'dispatched')
                        mocks.candidate.assert_called_once_with(self.folder, pending[0], HEAD, pending)
                        draft = mocks.packet['child']['assignment']['draft']
                        mocks.flow.ready.assert_called_once_with(
                            'source', self.folder, assignment=(draft, 'draft-hash'),
                            extend=True, enqueue=True, resume_queue=True,
                            inherited=(pending[0], 'generation'))
                        mocks.flow.go.assert_called_once_with(self.folder/'child', 'child-head')

    def test_dispatch_fallbacks_cannot_change_remaining_position(self):
        for native in (None, Mock(return_value=0), Mock(return_value=1),
                       Mock(return_value=True), Mock(return_value=2.0),
                       Mock(return_value=IntSubclass(2)), Mock(side_effect=RuntimeError('failed'))):
            with self.subTest(native=native), \
                    self.dispatching(KEYS[:4], [KEYS[1], KEYS[3]], native) as mocks:
                queue_handoff.dispatch_next(self.folder, HEAD)
                mocks.candidate.assert_called_once_with(self.folder, KEYS[1], HEAD,
                                                        [KEYS[1], KEYS[3]])

    def test_legacy_tuple_order_keeps_existing_selection_without_native(self):
        native = Mock(return_value=0)
        with self.dispatching(tuple(KEYS[:2]), [KEYS[1]], native) as mocks:
            queue_handoff.dispatch_next(self.folder, HEAD)
            native.assert_not_called()
            mocks.candidate.assert_called_once_with(self.folder, KEYS[1], HEAD, [KEYS[1]])

    def test_reordered_pending_is_rejected_before_candidate_and_approval(self):
        with self.dispatching(KEYS[:2], KEYS[1::-1], Mock(return_value=1)) as mocks:
            with self.assertRaisesRegex(ValueError, 'queue order changed'):
                queue_handoff.dispatch_next(self.folder, HEAD)
            mocks.candidate.assert_not_called()
            mocks.flow.ready.assert_not_called()

    def test_stale_generation_origin_or_child_is_rejected_before_approval(self):
        for change in ('generation', 'origin', 'child', 'candidate'):
            with self.subTest(change=change), \
                    self.dispatching(KEYS[:1], KEYS[:1], Mock(return_value=1)) as mocks:
                if change == 'candidate':
                    mocks.candidate.return_value = None
                elif change == 'child':
                    mocks.packet['child']['key'] = KEYS[1]
                else:
                    mocks.packet[change] = 'stale'
                with self.assertRaisesRegex(ValueError, 'queue registration changed'):
                    queue_handoff.dispatch_next(self.folder, HEAD)
                mocks.flow.ready.assert_not_called()
                mocks.flow.go.assert_not_called()


if __name__ == '__main__':
    unittest.main()
