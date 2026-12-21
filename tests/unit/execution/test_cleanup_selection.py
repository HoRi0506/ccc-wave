"""Exercise cleanup with mocked storage, locking, candidates and native results."""
import hashlib
import json
import sys
import unittest
from contextlib import ExitStack, contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

import queue_cleanup as subject


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode('utf-8')).hexdigest()


def enforce(condition, message):
    if not condition:
        raise RuntimeError(message)


class CleanupSelectionTests(unittest.TestCase):
    generation = 'a' * 32

    @contextmanager
    def case(self, values, inherited=(), events=None):
        parent = Path('/cleanup-test')
        pending = ['ticket-' + str(i) for i in range(len(values))]
        records = dict(zip(pending, values))
        snap = {'plan': 'plan', 'scope': {'session': 'session'}, 'queue_order': inherited}
        head = fingerprint(snap)
        events = [] if events is None else events
        active = [False]

        @contextmanager
        def guard(actual_parent):
            self.assertEqual(actual_parent, parent)
            self.assertFalse(active[0])
            active[0] = True
            events.append(('locked',))
            try:
                yield
            finally:
                active[0] = False
                events.append(('unlocked',))

        def read(path):
            self.assertTrue(active[0])
            return {'plan.json': snap, 'reserved.json': head}[path.name]

        def choose(actual_parent, key, actual_head, actual_pending):
            self.assertTrue(active[0])
            self.assertEqual((actual_parent, actual_head), (parent, head))
            self.assertIs(actual_pending, pending)
            events.append(('candidate', key))
            return records[key]

        native = Mock(side_effect=lambda name, width, eligible, carried: eligible & ~carried)
        mocks = {
            'locked': Mock(side_effect=guard), 'load': Mock(side_effect=read),
            'current': Mock(side_effect=lambda *args: self.assertTrue(active[0])),
            'digest': Mock(side_effect=fingerprint), 'require': Mock(side_effect=enforce),
            'binding': Mock(return_value=snap['scope']),
            'index': Mock(return_value=(37, pending)), 'candidate': Mock(side_effect=choose),
            'store': Mock(side_effect=lambda *args: self.assertTrue(active[0])),
            'publish': Mock(side_effect=lambda *args: self.assertTrue(active[0])),
        }
        with ExitStack() as stack:
            stack.enter_context(patch.multiple(subject, **mocks))
            stack.enter_context(patch.dict(sys.modules, {'native_metrics': SimpleNamespace(call=native)}))
            yield SimpleNamespace(parent=parent, pending=pending, snap=snap, head=head,
                                  native=native, events=events, **mocks)

    def exercise(self, fixture, values, inherited=()):
        generations = [None if key in inherited else value
                       for key, value in zip(fixture.pending, values)]
        ranks = [i for i, value in enumerate(generations, 1) if value]
        kept = [key for key, value in zip(fixture.pending, generations) if value is None]
        payload = [str(fixture.parent), fixture.head, 37, fixture.pending, generations]
        preview = subject.cleanup(fixture.parent)
        self.assertEqual(preview, dict(state='preview', positions=ranks,
                                       sha256=fingerprint(payload), waiting=len(values)))
        fixture.store.assert_not_called()
        fixture.publish.assert_not_called()
        if ranks:
            self.assertEqual(subject.cleanup(fixture.parent, preview['sha256']),
                             dict(state='withdrawn', positions=ranks, waiting=len(kept)))
            fixture.store.assert_called_once_with(fixture.parent, 37, kept)
            fixture.publish.assert_called_once_with(fixture.parent, kept)
        else:
            with self.assertRaisesRegex(RuntimeError, 'no orphan tickets'):
                subject.cleanup(fixture.parent, preview['sha256'])
            fixture.store.assert_not_called()
            fixture.publish.assert_not_called()
        self.assertEqual(fixture.locked.call_args_list, [call(fixture.parent)] * 2)
        self.assertEqual(fixture.current.call_args_list, [call(fixture.parent, fixture.snap)] * 2)
        self.assertEqual(fixture.load.call_args_list,
                         [call(fixture.parent/'plan.json'), call(fixture.parent/'reserved.json')] * 2)
        self.assertEqual(fixture.digest.call_args_list, [call(fixture.snap), call(payload)] * 2)
        self.assertEqual(fixture.index.call_count, 2)
        return generations

    def test_preview_and_withdraw_empty_inherited_active_and_recoverable(self):
        cases = [([], ()), ([None, None], ()),
                 ([self.generation] * 2, ('ticket-0', 'ticket-1')),
                 ([self.generation, None, self.generation, None, 'b' * 32],
                  ('ticket-0', 'ticket-3')),
                 ([self.generation] * 8, ('ticket-0', 'ticket-6')),
                 ([None] * 7 + [self.generation], ())]
        for values, inherited in cases:
            with self.subTest(values=values, inherited=inherited), self.case(values, inherited) as f:
                generations = self.exercise(f, values, inherited)
                eligible = sum(1 << i for i, value in enumerate(generations) if value is not None)
                carried = sum(1 << i for i, key in enumerate(f.pending) if key in inherited)
                self.assertEqual(f.native.call_args_list,
                                 [call('ccc_cleanup_mask', len(values), eligible, carried)] * 2)
                expected_calls = [call(f.parent, key, f.head, f.pending)
                                  for key in f.pending if key not in inherited]
                self.assertEqual(f.candidate.call_args_list, expected_calls * 2)

    def test_unavailable_bool_wrong_and_non_exact_integer_results_fall_back(self):
        class Integer(int):
            pass

        for result in [None, False, True, -1, 0, 2, 256, 1.0, '1', Integer(1)]:
            with self.subTest(result=result), self.case([self.generation, None]) as f:
                f.native.side_effect = None
                f.native.return_value = result
                self.exercise(f, [self.generation, None])
                selected = subject._selection_mask([self.generation, None], 0)
                self.assertIs(type(selected), int)
                self.assertEqual(selected, 1)
                self.assertEqual(f.native.call_args_list, [call('ccc_cleanup_mask', 2, 1, 0)] * 3)

    def test_native_exceptions_fall_back(self):
        for error in [RuntimeError('native failed'), AttributeError('missing export'), OSError('load')]:
            with self.subTest(error=error), self.case([None, self.generation]) as f:
                f.native.side_effect = error
                self.exercise(f, [None, self.generation])
                self.assertEqual(f.native.call_args_list, [call('ccc_cleanup_mask', 2, 2, 0)] * 2)

    def test_missing_module_or_call_falls_back(self):
        for module in [None, SimpleNamespace()]:
            with self.subTest(module=module), self.case([self.generation]) as f:
                with patch.dict(sys.modules, {'native_metrics': module}):
                    self.exercise(f, [self.generation])
                f.native.assert_not_called()

    def test_nonstandard_candidates_preserve_truthy_ranks_and_none_only_kept(self):
        class Generation(str):
            pass

        cases = [[None, '', 0, False, [], {}, 'invalid', True],
                 ['A' * 32, 'a' * 31, 23, None],
                 [Generation(self.generation), None, 0, True]]
        for values in cases:
            with self.subTest(values=values), self.case(values) as f:
                self.exercise(f, values)
                f.native.assert_not_called()

    def test_width_above_native_limit_preserves_python_selection(self):
        values = [self.generation, None] * 4 + [self.generation]
        with self.case(values) as f:
            self.exercise(f, values)
            f.native.assert_not_called()

    def test_each_membership_check_immediately_precedes_its_candidate(self):
        events = []

        class Inherited(list):
            def __contains__(self, key):
                events.append(('contains', key))
                return super().__contains__(key)

        inherited = Inherited(['ticket-1'])
        with self.case([self.generation, self.generation, None], inherited, events) as f:
            self.assertEqual(subject.cleanup(f.parent)['positions'], [1])
            self.assertEqual(events, [('locked',), ('contains', 'ticket-0'),
                                      ('candidate', 'ticket-0'), ('contains', 'ticket-1'),
                                      ('contains', 'ticket-2'), ('candidate', 'ticket-2'),
                                      ('unlocked',)])
            f.native.assert_called_once_with('ccc_cleanup_mask', 3, 1, 2)

    def test_candidates_are_rechecked_before_withdrawal(self):
        with self.case([self.generation]) as f:
            preview = subject.cleanup(f.parent)
            f.candidate.side_effect = lambda *args: None
            with self.assertRaisesRegex(RuntimeError, 'queue changed'):
                subject.cleanup(f.parent, preview['sha256'])
            self.assertEqual(f.candidate.call_count, 2)
            self.assertEqual(f.locked.call_count, 2)
            f.store.assert_not_called()
            f.publish.assert_not_called()

    def test_stale_sha_rejects_otherwise_eligible_withdrawal(self):
        with self.case([self.generation]) as f:
            with self.assertRaisesRegex(RuntimeError, 'queue changed'):
                subject.cleanup(f.parent, 'stale')
            f.native.assert_called_once_with('ccc_cleanup_mask', 1, 1, 0)
            f.store.assert_not_called()
            f.publish.assert_not_called()

    def test_completion_and_scope_guards_precede_selection(self):
        for failure in ['completion', 'binding', 'reserved', 'session']:
            with self.subTest(failure=failure), self.case([self.generation]) as f:
                if failure == 'completion':
                    f.current.side_effect = RuntimeError('completion changed')
                elif failure == 'binding':
                    f.binding.return_value = {}
                elif failure == 'reserved':
                    f.load.side_effect = lambda path: f.snap if path.name == 'plan.json' else 'changed'
                else:
                    f.snap['scope']['session'] = ''
                with self.assertRaises(RuntimeError):
                    subject.cleanup(f.parent)
                f.index.assert_not_called()
                f.candidate.assert_not_called()
                f.native.assert_not_called()
                f.store.assert_not_called()
                f.publish.assert_not_called()
