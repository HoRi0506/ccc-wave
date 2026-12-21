"""Check that status queries repair only a view left stale by an interruption.

Queue, view and plan files are real. Session binding, revision currency and the
runner observation are patched so each guard can be failed on its own.
"""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from addition_queue import index, store
from completion import persist
from plan import digest
import queue_cleanup
import queue_display
import queue_lease


A, B, C = 'a' * 64, 'b' * 64, 'c' * 64
SCOPE = {'session': 'session-1'}


class Interrupted(BaseException):
    pass


class QueueReconcile(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.parent = Path(folder.name).resolve()
        self.view = self.parent/'queue-view.json'
        self.write_plan(SCOPE)
        persist(self.parent/'frame.json', {'rows': []})
        self.start(patch.dict(os.environ, {'CCC_LIVE_SOCKET': ''}))
        self.binding = self.start(patch('session_scope.binding', return_value=dict(SCOPE)))
        self.current = self.start(patch('completion.current'))
        self.start(patch('runner_state.observe', return_value='idle'))
        self.state = self.start(patch('queue_lease.state', return_value='recoverable'))

    def start(self, patcher):
        value = patcher.start()
        self.addCleanup(patcher.stop)
        return value

    def write_plan(self, scope):
        snap = {'plan': {}, 'scope': scope}
        persist(self.parent/'plan.json', snap)
        persist(self.parent/'reserved.json', digest(snap))

    def write_view(self, labels, version=3):
        persist(self.view, dict(labels=labels, version=version))

    def read_view(self):
        return json.loads(self.view.read_text(encoding='utf-8'))

    def check_overview(self, pending, states):
        before = index(self.parent)
        result = queue_lease.overview(self.parent)
        self.assertEqual(set(result), {'waiting', 'queue_states'})
        self.assertEqual(list(result['waiting']), pending)
        self.assertEqual(result['queue_states'], states)
        self.assertEqual(index(self.parent), before)

    def check_unchanged_when_empty(self):
        before = self.view.read_bytes()
        self.check_overview([], [])
        self.assertEqual(self.view.read_bytes(), before)

    def test_partial_withdrawal_keeps_remaining_titles_once(self):
        store(self.parent, 0, [C, A])
        self.write_view({A: 'First', B: 'Gone', C: 'Third'})
        self.check_overview([C, A], ['recoverable'] * 2)
        expected = {'labels': {A: 'First', C: 'Third'}, 'version': 4}
        self.assertEqual(self.read_view(), expected)
        before = self.view.read_bytes()
        self.check_overview([C, A], ['recoverable'] * 2)
        self.assertEqual(self.view.read_bytes(), before)

    def test_full_withdrawal_clears_labels_once(self):
        store(self.parent, 0, [])
        self.write_view({A: 'First', B: 'Second'})
        self.check_overview([], [])
        self.assertEqual(self.read_view(), {'labels': {}, 'version': 4})
        self.check_unchanged_when_empty()
        self.state.assert_not_called()

    def test_cleanup_interrupted_before_publish_is_repaired(self):
        store(self.parent, 0, [A, B])
        self.write_view({A: 'First', B: 'Second'})
        before = self.view.read_bytes()

        def candidate(parent, ticket, head, pending):
            return '1' * 32 if ticket == A else None

        with patch('queue_cleanup.binding', return_value=dict(SCOPE)), \
                patch('queue_cleanup.current'), \
                patch('queue_cleanup.candidate', side_effect=candidate), \
                patch('queue_cleanup.publish', side_effect=Interrupted):
            preview = queue_cleanup.cleanup(self.parent)
            with self.assertRaises(Interrupted):
                queue_cleanup.cleanup(self.parent, preview['sha256'])
        self.assertEqual(self.view.read_bytes(), before)
        self.check_overview([B], ['recoverable'])
        self.assertEqual(self.read_view(), {'labels': {B: 'Second'}, 'version': 4})

    def test_matching_members_ignore_order_and_skip_guards(self):
        self.write_view({A: 'First', B: 'Second'})
        before = self.view.read_bytes()
        for pending in ([A, B], [B, A]):
            with self.subTest(pending=pending):
                queue_display.reconcile(self.parent, pending)
                self.assertEqual(self.view.read_bytes(), before)
        self.current.assert_not_called()
        self.binding.assert_not_called()

    def test_missing_view_is_not_created(self):
        for pending, states in (([], []), ([A], ['recoverable'])):
            with self.subTest(pending=pending):
                store(self.parent, 0, pending)
                self.check_overview(pending, states)
                self.assertFalse(self.view.exists())

    def test_invalid_views_are_left_alone(self):
        good = {A: 'First'}
        views = [[], None, {}, {'labels': good}, {'version': 3},
                 {'labels': good, 'version': 3, 'extra': 1},
                 {'labels': [A], 'version': 3}, {'labels': None, 'version': 3}]
        views += [{'labels': {key: 'First'}, 'version': 3}
                  for key in ('', 'a' * 63, 'a' * 65, 'A' * 64, 'g' * 64)]
        views += [{'labels': {A: title}, 'version': 3} for title in ('', None, 1, ['x'])]
        views += [{'labels': good, 'version': version}
                  for version in (0, -1, True, 1.0, '1', None)]
        store(self.parent, 0, [])
        for raw in [json.dumps(view) for view in views] + ['', '{']:
            with self.subTest(raw=raw):
                self.view.write_text(raw, encoding='utf-8')
                self.check_unchanged_when_empty()
        self.current.assert_not_called()

    def test_other_session_is_left_alone(self):
        store(self.parent, 0, [])
        self.write_view({A: 'First'})
        self.binding.return_value = {'session': 'session-2'}
        self.check_unchanged_when_empty()
        self.binding.assert_called_once_with({}, self.parent)

    def test_other_session_with_waiting_work_still_holds(self):
        store(self.parent, 0, [B])
        self.write_view({A: 'First', B: 'Second'})
        before = self.view.read_bytes()
        self.binding.return_value = {'session': 'session-2'}
        self.check_overview([B], ['hold'])
        self.assertEqual(self.view.read_bytes(), before)

    def test_empty_session_is_left_alone(self):
        store(self.parent, 0, [])
        self.write_view({A: 'First'})
        for session in ('', None):
            with self.subTest(session=session):
                self.write_plan({'session': session})
                self.binding.return_value = {'session': session}
                self.check_unchanged_when_empty()

    def test_previous_revision_is_left_alone(self):
        store(self.parent, 0, [])
        self.write_view({A: 'First'})
        self.current.side_effect = ValueError('superseded')
        self.check_unchanged_when_empty()
        self.current.assert_called_once()

    def test_reservation_mismatch_is_left_alone(self):
        store(self.parent, 0, [])
        self.write_view({A: 'First'})
        persist(self.parent/'reserved.json', '0' * 64)
        self.check_unchanged_when_empty()
        (self.parent/'reserved.json').unlink()
        self.check_unchanged_when_empty()

    def test_missing_or_damaged_plan_is_left_alone(self):
        self.write_view({A: 'First'})
        before = self.view.read_bytes()
        path = self.parent/'plan.json'
        for raw in ('{', '[]', '{}'):
            with self.subTest(raw=raw):
                path.write_text(raw, encoding='utf-8')
                queue_display.reconcile(self.parent, [])
                self.assertEqual(self.view.read_bytes(), before)
        path.unlink()
        queue_display.reconcile(self.parent, [])
        self.assertEqual(self.view.read_bytes(), before)

    def test_unexpected_guard_errors_preserve_empty_query(self):
        store(self.parent, 0, [])
        self.write_view({A: 'First'})
        for error in (OSError('x'), KeyError('x'), RuntimeError('x')):
            with self.subTest(error=error):
                self.binding.side_effect = error
                self.check_unchanged_when_empty()

    def test_failed_write_preserves_query_and_retries_later(self):
        store(self.parent, 0, [])
        self.write_view({A: 'First'})
        with patch('queue_display.persist', side_effect=OSError('full')) as write:
            self.check_unchanged_when_empty()
        write.assert_called_once()
        self.check_overview([], [])
        self.assertEqual(self.read_view(), {'labels': {}, 'version': 4})


if __name__ == '__main__':
    unittest.main()
