import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import event_summary


_MISSING = object()
_MANY = 1 << 56


class _Ctypes:
    c_char_p = object()
    c_int64 = object()


class _Integer(int):
    pass


class _Function:
    def __init__(self, value):
        self.value = value
        self.argtypes = [_Ctypes.c_char_p, _Ctypes.c_int64]
        self.restype = _Ctypes.c_int64
        self.calls = []

    def __call__(self, *args):
        self.calls.append(args)
        if isinstance(self.value, Exception):
            raise self.value
        return self.value


def _events(size, count):
    events = [{'type': 'item.completed'} for _ in range(size)]
    indexes = ([size - 1] if count == 1 else
               [(size - 1) * i // (count - 1) for i in range(count)])
    repeated = {'type': 'turn.completed'}
    for i, index in enumerate(indexes):
        events[index] = repeated if i % 2 == 0 else {'type': 'turn.completed'}
    return events


def _found(events):
    return [i + 1 for i, event in enumerate(events)
            if event.get('type') == 'turn.completed']


def _encoded(events):
    found = _found(events)
    return (_MANY if len(found) > 4 else
            sum(index << (14 * slot) for slot, index in enumerate(found)))


def _functions(events, positions=_MISSING):
    found = _found(events)
    functions = {'ccc_turn_index': _Function(found[0] if len(found) == 1 else 0)}
    if positions is not _MISSING:
        functions['ccc_turn_positions'] = _Function(positions)
    return functions


class TurnPositionsTests(unittest.TestCase):
    def _run(self, events, functions, facade=False, ctypes=_Ctypes):
        metrics = SimpleNamespace(_ctypes=ctypes, _load=lambda: functions)
        with patch.object(event_summary, '_native_metrics', metrics):
            function = event_summary.select_turns if facade else event_summary._native_turns
            return function(events)

    def _same(self, actual, expected):
        self.assertIsNotNone(actual)
        self.assertEqual(len(actual), len(expected))
        for left, right in zip(actual, expected):
            self.assertIs(left, right)

    def test_boundaries_counts_identity_and_single_native_call(self):
        for size in (1023, 1024, 8192):
            for count in range(7):
                with self.subTest(size=size, count=count):
                    events = _events(size, count)
                    functions = _functions(events, _encoded(events))
                    functions['ccc_turn_index'].argtypes = tuple(
                        functions['ccc_turn_index'].argtypes)
                    result = self._run(events, functions)
                    self._same(result, [events[index - 1] for index in _found(events)])
                    used = 'ccc_turn_positions' if size >= 1024 else 'ccc_turn_index'
                    unused = 'ccc_turn_index' if size >= 1024 else 'ccc_turn_positions'
                    packed = bytes(int(e['type'] == 'turn.completed') for e in events)
                    self.assertEqual(functions[used].calls, [(packed, size)])
                    self.assertEqual(functions[unused].calls, [])

    def test_old_library_retains_all_counts_and_boundaries(self):
        for size in (1023, 1024, 8192):
            for count in range(7):
                events = _events(size, count)
                functions = _functions(events)
                self._same(self._run(events, functions),
                           [events[index - 1] for index in _found(events)])
                self.assertEqual(len(functions['ccc_turn_index'].calls), 1)

    def test_forged_positions_fall_back_without_calling_index(self):
        for count in range(7):
            events = _events(1024, count)
            good = _encoded(events)
            found = _found(events)
            bad = [-1, True, False, 0.0, None, str(good), _Integer(good),
                   good ^ 1, 1 << 63, _MANY - 1, _MANY + 1]
            if count <= 4:
                bad.append(good | (1 << (14 * count)))
            else:
                bad.extend([0, sum(p << (14 * i) for i, p in enumerate(found[:4]))])
            if 2 <= count <= 4:
                bad.extend([found[1] | (found[0] << 14),
                            found[0] | (found[0] << 14)])
            for value in bad:
                with self.subTest(count=count, value=value):
                    functions = _functions(events, value)
                    self.assertIsNone(self._run(events, functions))
                    self._same(self._run(events, functions, facade=True),
                               [events[index - 1] for index in found])
                    self.assertEqual(functions['ccc_turn_index'].calls, [])
                    self.assertEqual(len(functions['ccc_turn_positions'].calls), 2)

    def test_both_signatures_are_required_before_invocation(self):
        events = _events(1024, 2)
        valid = [_Ctypes.c_char_p, _Ctypes.c_int64]
        for name in ('ccc_turn_index', 'ccc_turn_positions'):
            for arguments, restype in ((None, _Ctypes.c_int64),
                                       (valid[::-1], _Ctypes.c_int64),
                                       (valid + valid, _Ctypes.c_int64),
                                       (valid, None)):
                functions = _functions(events, _encoded(events))
                functions[name].argtypes = arguments
                functions[name].restype = restype
                self.assertIsNone(self._run(events, functions))
                self.assertEqual(functions['ccc_turn_index'].calls, [])
                self.assertEqual(functions['ccc_turn_positions'].calls, [])
        functions = _functions(events, _encoded(events))
        functions.pop('ccc_turn_index')
        self.assertIsNone(self._run(events, functions))
        self.assertEqual(functions['ccc_turn_positions'].calls, [])
        events = _events(1023, 2)
        functions = _functions(events, _encoded(events))
        functions['ccc_turn_positions'].argtypes = None
        self._same(self._run(events, functions), [events[0], events[-1]])
        self.assertEqual(functions['ccc_turn_positions'].calls, [])

    def test_native_errors_and_unavailable_metrics_fall_back(self):
        for size in (1023, 1024):
            events = _events(size, 3)
            functions = _functions(events, _encoded(events))
            name = 'ccc_turn_positions' if size >= 1024 else 'ccc_turn_index'
            functions[name].value = RuntimeError('optional ABI unavailable')
            self.assertIsNone(self._run(events, functions))
            self._same(self._run(events, functions, facade=True),
                       [events[index - 1] for index in _found(events)])
        events = _events(1024, 1)
        metrics = SimpleNamespace(_ctypes=_Ctypes,
                                  _load=Mock(side_effect=RuntimeError('load')))
        with patch.object(event_summary, '_native_metrics', metrics):
            self.assertIsNone(event_summary._native_turns(events))
            self._same(event_summary.select_turns(events), [events[-1]])
        with patch.object(event_summary, '_native_metrics', None):
            self.assertIsNone(event_summary._native_turns(events))
        self.assertIsNone(self._run(events, None))
        self.assertIsNone(self._run(events, _functions(events), ctypes=None))

    def test_exact_types_and_length_guards_precede_loading(self):
        class ListSubclass(list):
            pass

        class DictSubclass(dict):
            pass

        load = Mock(side_effect=AssertionError('must not load'))
        metrics = SimpleNamespace(_ctypes=_Ctypes, _load=load)
        cases = [[], _events(8193, 1), ListSubclass(_events(1024, 1)),
                 tuple(_events(1024, 1)), [object()],
                 [DictSubclass(type='turn.completed')]]
        with patch.object(event_summary, '_native_metrics', metrics):
            for events in cases:
                self.assertIsNone(event_summary._native_turns(events))
        load.assert_not_called()

    def test_legacy_result_checks_are_preserved(self):
        for count in (0, 1, 2):
            events = _events(1024, count)
            good = _found(events)[0] if count == 1 else 0
            for value in (-1, True, False, None, _Integer(good), 1025, good ^ 1):
                functions = _functions(events)
                functions['ccc_turn_index'].value = value
                self.assertIsNone(self._run(events, functions))
                self._same(self._run(events, functions, facade=True),
                           [events[index - 1] for index in _found(events)])

    def test_bind_is_independent_and_does_not_invoke_exports(self):
        names = ('ccc_turn_index', 'ccc_turn_positions', 'ccc_reply_diagnostic',
                 'ccc_reply_boundary', 'ccc_reply_thread', 'ccc_reply_body')
        exports = {name: _Function(0) for name in names}
        library = SimpleNamespace(**exports)
        bound = {}
        event_summary.bind(library, bound, _Ctypes)
        self.assertEqual(set(bound), set(names))
        self.assertEqual(bound['ccc_turn_positions'].argtypes,
                         [_Ctypes.c_char_p, _Ctypes.c_int64])
        self.assertIs(bound['ccc_turn_positions'].restype, _Ctypes.c_int64)
        for function in exports.values():
            self.assertEqual(function.calls, [])
        for unavailable in (None, object()):
            library.ccc_turn_positions = unavailable
            event_summary.bind(library, bound, _Ctypes)
            self.assertEqual(set(bound), set(names) - {'ccc_turn_positions'})
        del library.ccc_turn_positions
        event_summary.bind(library, bound, _Ctypes)
        self.assertEqual(set(bound), set(names) - {'ccc_turn_positions'})


if __name__ == '__main__':
    unittest.main()
