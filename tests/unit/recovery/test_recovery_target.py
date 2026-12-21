import importlib.util
import unittest
from unittest import mock

import recovery_target
from recovery_target import match_target


_TOKEN = '0123456789abcdef:1'
_OTHER = '0123456789abcdef:2'


class _LookupKey:
    def __init__(self, name, on_lookup):
        self.name = name
        self.on_lookup = on_lookup

    def __hash__(self):
        return hash(self.name)

    def __eq__(self, other):
        if type(other) is str and other == self.name:
            self.on_lookup()
            return True
        return False


def _tracked_item(token, state, events, action=None):
    def state_lookup():
        events.append('state')
        if action is not None:
            action()

    return {
        _LookupKey('state', state_lookup): state,
        _LookupKey('token', lambda: events.append('token')): token,
    }


class Target(unittest.TestCase):
    def test_must_be_unique_current_and_held(self):
        token = '0123456789abcdef:1'
        a = dict(token=token,state='interrupted')
        b = dict(token=token+'2',state='interrupted')
        self.assertEqual(match_target([b,a],token),1)
        for extra in [dict(state='unknown'),a,dict(a,state='active')]:
            self.assertIsNone(match_target([extra,a],token))
        self.assertIsNone(match_target([dict(a,state='active')],token))
        for code in [token+'0',token[:-1]+'01',token[:-1]+'256',token.upper(),None]:
            self.assertIsNone(match_target([a],code))

    def test_native_boundaries_and_arguments(self):
        for size, index in ((1, 0), (8, 7), (9, 8)):
            with self.subTest(size=size):
                items = [dict(token=_OTHER, state='interrupted') for _ in range(size)]
                items[index]['token'] = _TOKEN
                with mock.patch.object(recovery_target, '_native_call', return_value=index + 1) as native:
                    self.assertEqual(match_target(items, _TOKEN), index)
                if size <= 8:
                    native.assert_called_once_with('ccc_interrupt', size, 1 << index)
                else:
                    native.assert_not_called()
        with mock.patch.object(recovery_target, '_native_call') as native:
            self.assertIsNone(match_target([], _TOKEN))
        native.assert_not_called()

    def test_zero_matches_and_active_matches_reach_native(self):
        for size in (1, 8):
            for active_match in (False, True):
                with self.subTest(size=size, active_match=active_match):
                    items = [dict(token=_OTHER, state='interrupted') for _ in range(size)]
                    if active_match:
                        items[0] = dict(token=_TOKEN, state='active')
                    mask = int(active_match)
                    with mock.patch.object(recovery_target, '_native_call', return_value=mask) as native:
                        self.assertIsNone(match_target(items, _TOKEN))
                    native.assert_called_once_with('ccc_interrupt', size, mask)

    def test_duplicate_matches_stop_before_later_lookups(self):
        for first in ('active', 'interrupted'):
            for second in ('active', 'interrupted'):
                with self.subTest(first=first, second=second):
                    events = []
                    items = [dict(token=_TOKEN, state=first),
                             dict(token=_TOKEN, state=second),
                             _tracked_item(_OTHER, 'interrupted', events)]
                    with mock.patch.object(recovery_target, '_native_call') as native:
                        self.assertIsNone(match_target(items, _TOKEN))
                    native.assert_not_called()
                    self.assertEqual(events, [])

    def test_validation_and_get_order_precede_native(self):
        events = []
        bad = _tracked_item(_TOKEN, 'unknown', events)
        with mock.patch.object(recovery_target, '_native_call') as native:
            self.assertIsNone(match_target([bad], _TOKEN))
            for bad in (None, {}, dict(token=_TOKEN, state=1),
                        dict(token='invalid', state='interrupted')):
                self.assertIsNone(match_target([dict(token=_TOKEN, state='interrupted'), bad], _TOKEN))
        native.assert_not_called()
        self.assertEqual(events, ['state', 'token'])

    def test_invalid_native_results_fall_back_without_repeating_lookups(self):
        class IntSubclass(int):
            pass

        for result in (None, True, False, 0, -1, 2, 256, 1.0, '1',
                       object(), (1,), IntSubclass(1)):
            with self.subTest(result=result):
                events = []
                item = _tracked_item(_TOKEN, 'interrupted', events)
                with mock.patch.object(recovery_target, '_native_call', return_value=result) as native:
                    self.assertEqual(match_target([item], _TOKEN), 0)
                native.assert_called_once_with('ccc_interrupt', 1, 1)
                self.assertEqual(events, ['state', 'token'])
        items = [dict(token=_OTHER, state='interrupted') for _ in range(8)]
        items[7]['token'] = _TOKEN
        with mock.patch.object(recovery_target, '_native_call', return_value=1):
            self.assertEqual(match_target(items, _TOKEN), 7)
        items[7]['token'] = _OTHER
        with mock.patch.object(recovery_target, '_native_call', return_value=8):
            self.assertIsNone(match_target(items, _TOKEN))

    def test_native_exceptions_and_absence_do_not_repeat_lookups(self):
        for failure in (RuntimeError, TypeError, OSError):
            with self.subTest(failure=failure):
                events = []
                item = _tracked_item(_TOKEN, 'interrupted', events)
                with mock.patch.object(recovery_target, '_native_call', side_effect=failure) as native:
                    self.assertEqual(match_target([item], _TOKEN), 0)
                native.assert_called_once_with('ccc_interrupt', 1, 1)
                self.assertEqual(events, ['state', 'token'])
        events = []
        item = _tracked_item(_TOKEN, 'interrupted', events)
        with mock.patch.object(recovery_target, '_native_call', None):
            self.assertEqual(match_target([item], _TOKEN), 0)
        self.assertEqual(events, ['state', 'token'])

    def test_import_failure_is_safe(self):
        original_import = __import__
        for failure in (ImportError, RuntimeError):
            with self.subTest(failure=failure):
                def unavailable(name, *args, **kwargs):
                    if name == 'native_metrics':
                        raise failure('native unavailable')
                    return original_import(name, *args, **kwargs)

                spec = importlib.util.spec_from_file_location(
                    '_recovery_target_without_native', recovery_target.__file__)
                module = importlib.util.module_from_spec(spec)
                with mock.patch('builtins.__import__', side_effect=unavailable):
                    spec.loader.exec_module(module)
                self.assertIsNone(module._native_call)
                self.assertEqual(module.match_target(
                    [dict(token=_TOKEN, state='interrupted')], _TOKEN), 0)

    def test_growth_preserves_observed_indices_and_duplicate_rejection(self):
        for size, appended_token, expected in ((1, _OTHER, 0),
                                                (1, _TOKEN, None),
                                                (8, _TOKEN, 8)):
            with self.subTest(size=size, appended_token=appended_token):
                events = []
                items = [dict(token=_OTHER, state='interrupted') for _ in range(size)]
                initial_token = _TOKEN if size == 1 else _OTHER
                def grow():
                    items.append(dict(token=appended_token, state='interrupted'))

                items[0] = _tracked_item(initial_token, 'interrupted', events, grow)
                with mock.patch.object(recovery_target, '_native_call') as native:
                    self.assertEqual(match_target(items, _TOKEN), expected)
                native.assert_not_called()
                self.assertEqual(events, ['state', 'token'])

    def test_shrinkage_preserves_original_traversal(self):
        for size in (2, 8, 9):
            with self.subTest(size=size):
                events = []
                items = [dict(token=_OTHER, state='interrupted') for _ in range(size)]
                def shrink():
                    del items[1:]

                items[0] = _tracked_item(_TOKEN, 'interrupted', events, shrink)
                with mock.patch.object(recovery_target, '_native_call') as native:
                    self.assertEqual(match_target(items, _TOKEN), 0)
                native.assert_not_called()
                self.assertEqual(events, ['state', 'token'])
        events = []
        items = [dict(token=_OTHER, state='interrupted')]
        items.append(_tracked_item(_TOKEN, 'interrupted', events, lambda: items.pop(0)))
        with mock.patch.object(recovery_target, '_native_call') as native:
            self.assertEqual(match_target(items, _TOKEN), 1)
        native.assert_not_called()
        self.assertEqual(events, ['state', 'token'])

    def test_native_mutation_cannot_change_captured_advice(self):
        items = [dict(token=_TOKEN, state='interrupted')]
        def native(name, n, mask):
            items.clear()
            return 1

        with mock.patch.object(recovery_target, '_native_call', side_effect=native) as call:
            self.assertEqual(match_target(items, _TOKEN), 0)
        call.assert_called_once_with('ccc_interrupt', 1, 1)
