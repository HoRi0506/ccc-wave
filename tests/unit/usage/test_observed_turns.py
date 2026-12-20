"""Observer dispatch and packaging regressions (Python 3.9).

Execution, performance and installed-binary parity remain unverified here;
these checks are intended for the host's existing test workflow.
"""

import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest import mock

import event_overlay
import response_decode


def events_of_size(size):
    return [
        {"type": "turn.completed" if index % 3 == 0 else "item.completed"}
        for index in range(size)
    ]


class ObservedTurnsTests(unittest.TestCase):
    def test_boundaries_preserve_order_identity_and_input(self):
        for size in (16, 17, 64, 65):
            with self.subTest(size=size):
                events = events_of_size(size)
                events[-1] = events[0]
                snapshot = list(events)
                wanted = [e for e in events if e.get('type') == 'turn.completed']
                with mock.patch.object(response_decode, '_event_summary', None):
                    with mock.patch.object(
                        response_decode, 'select_turns', wraps=response_decode.select_turns,
                    ) as delegate:
                        actual = response_decode.select_observed_turns(events)
                self.assertIs(type(actual), list)
                self.assertIsNot(actual, events)
                self.assertEqual(len(actual), len(wanted))
                self.assertTrue(all(a is b for a, b in zip(actual, wanted)))
                self.assertEqual(len(events), len(snapshot))
                self.assertTrue(all(a is b for a, b in zip(events, snapshot)))
                if size in (17, 64):
                    delegate.assert_not_called()
                else:
                    delegate.assert_called_once_with(events)

    def test_public_policy_stays_at_sixteen(self):
        for size in (16, 17, 64, 65):
            with self.subTest(size=size):
                events = events_of_size(size)
                helper = mock.Mock(return_value=mock.sentinel.native)
                with mock.patch.object(
                    response_decode, '_event_summary', SimpleNamespace(select_turns=helper),
                ):
                    actual = response_decode.select_turns(events)
                if size == 16:
                    helper.assert_not_called()
                    self.assertEqual(actual, events[::3])
                else:
                    helper.assert_called_once_with(events)
                    self.assertIs(actual, mock.sentinel.native)

    def test_all_other_inputs_delegate_without_conversion(self):
        class ListSubclass(list):
            pass

        cases = [events_of_size(n) for n in (0, 1, 16, 65, 100)]
        cases += [ListSubclass(events_of_size(17)), ListSubclass(events_of_size(64)),
                  tuple(events_of_size(17)), iter(events_of_size(64)), None]
        for events in cases:
            with self.subTest(kind=type(events)):
                with mock.patch.object(
                    response_decode, 'select_turns', return_value=mock.sentinel.result,
                ) as delegate:
                    actual = response_decode.select_observed_turns(events)
                self.assertIs(actual, mock.sentinel.result)
                delegate.assert_called_once()
                self.assertIs(delegate.call_args.args[0], events)

    def test_fast_path_reads_current_events(self):
        events = [{} for _ in range(17)]
        with mock.patch.object(response_decode, 'select_turns') as delegate:
            self.assertEqual(response_decode.select_observed_turns(events), [])
            events[3]['type'] = 'turn.completed'
            self.assertIs(response_decode.select_observed_turns(events)[0], events[3])
            events[3]['type'] = 'turn.failed'
            self.assertEqual(response_decode.select_observed_turns(events), [])
        delegate.assert_not_called()

    def test_fast_path_preserves_exception_and_evaluation_order(self):
        for size in (17, 64):
            with self.subTest(size=size):
                error = RuntimeError('get failed')
                first = SimpleNamespace(get=mock.Mock(return_value='turn.completed'))
                broken = SimpleNamespace(get=mock.Mock(side_effect=error))
                later = SimpleNamespace(get=mock.Mock())
                events = [first, broken, later] + [{} for _ in range(size - 3)]
                with mock.patch.object(response_decode, 'select_turns') as delegate:
                    with self.assertRaises(RuntimeError) as caught:
                        response_decode.select_observed_turns(events)
                self.assertIs(caught.exception, error)
                first.get.assert_called_once_with('type')
                broken.get.assert_called_once_with('type')
                later.get.assert_not_called()
                delegate.assert_not_called()
                with self.assertRaises(AttributeError):
                    response_decode.select_observed_turns([None] + events[1:])

    def test_delegated_errors_propagate(self):
        for size in (16, 65):
            error = RuntimeError('delegate failed')
            with mock.patch.object(response_decode, 'select_turns', side_effect=error):
                with self.assertRaises(RuntimeError) as caught:
                    response_decode.select_observed_turns(events_of_size(size))
            self.assertIs(caught.exception, error)


class ObservedOverlayTests(unittest.TestCase):
    forms = (event_overlay._BEFORE, event_overlay._AFTER, event_overlay._OBSERVED_AFTER)

    def test_three_formats_mode_other_items_and_idempotence(self):
        for form in self.forms:
            for indent in (b'    ', b'\t'):
                with self.subTest(form=form, indent=indent):
                    prefix, suffix = b'# prefix\r\n', b'\r\n# suffix\r\n'
                    body = prefix + indent + form.lstrip(b' ') + suffix
                    mode, other = object(), (b'untouched', 0o600)
                    items = {event_overlay._KEY: (body, mode), 'other': other}
                    event_overlay.apply(items)
                    expected = prefix + indent + self.forms[2].lstrip(b' ') + suffix
                    self.assertEqual(items[event_overlay._KEY][0], expected)
                    self.assertIs(items[event_overlay._KEY][1], mode)
                    self.assertIs(items['other'], other)
                    patched = items[event_overlay._KEY]
                    event_overlay.apply(items)
                    self.assertIs(items[event_overlay._KEY], patched)

    def test_rejects_missing_duplicate_mixed_and_partial_boundaries(self):
        bodies = [b'', b' turns = []\n']
        for form in self.forms:
            bodies += [form + b'\n' + form, b'#' + form, form + b' # suffix',
                       form + b' + extra', form[:-1],
                       form + b'\n#' + form.lstrip(b' ')]
        bodies += [left + b'\n' + right for left in self.forms
                   for right in self.forms if left != right]
        for body in bodies:
            with self.subTest(body=body):
                original = (body, 0o755)
                items = {event_overlay._KEY: original, 'other': (b'other', 0o644)}
                snapshot = dict(items)
                with self.assertRaises(ValueError):
                    event_overlay.apply(items)
                self.assertEqual(items, snapshot)
                self.assertIs(items[event_overlay._KEY], original)
        with self.assertRaises(KeyError):
            event_overlay.apply({})

    def patched_observer(self, form):
        body = (b'def tokens(provider, events):\n'
                b"    if provider != 'codex':\n        return None\n"
                b'   ' + form + b'\n    return turns\n')
        items = {event_overlay._KEY: (body, 0o755)}
        event_overlay.apply(items)
        namespace = {}
        exec(compile(items[event_overlay._KEY][0], '<observer fixture>', 'exec'), namespace)
        return namespace['tokens']

    def test_upgraded_observer_looks_up_new_helper_only_for_codex(self):
        for form in self.forms:
            with self.subTest(form=form):
                observer = self.patched_observer(form)
                module = ModuleType('response_decode')
                module.select_observed_turns = mock.Mock(return_value=mock.sentinel.turns)
                module.select_turns = mock.Mock(side_effect=AssertionError('old helper'))
                events = events_of_size(17)
                with mock.patch.dict(sys.modules, {'response_decode': module}):
                    self.assertIsNone(observer('other', events))
                    module.select_observed_turns.assert_not_called()
                    self.assertIs(observer('codex', events), mock.sentinel.turns)
                module.select_observed_turns.assert_called_once_with(events)
                module.select_turns.assert_not_called()

    def test_missing_module_or_helper_keeps_comprehension(self):
        for form in self.forms:
            observer = self.patched_observer(form)
            for missing_module in (True, False):
                with self.subTest(form=form, missing_module=missing_module):
                    with mock.patch.dict(sys.modules):
                        if missing_module:
                            sys.modules.pop('response_decode', None)
                        else:
                            sys.modules['response_decode'] = ModuleType('response_decode')
                        for size in (16, 17, 64, 65):
                            events = events_of_size(size)
                            actual = observer('codex', events)
                            wanted = events[::3]
                            self.assertIs(type(actual), list)
                            self.assertIsNot(actual, events)
                            self.assertEqual(len(actual), len(wanted))
                            self.assertTrue(all(a is b for a, b in zip(actual, wanted)))
                        with self.assertRaises(AttributeError):
                            observer('codex', [None])

    def test_observer_helper_errors_are_not_hidden(self):
        observer = self.patched_observer(event_overlay._AFTER)
        module = ModuleType('response_decode')
        error = RuntimeError('observer failed')
        module.select_observed_turns = mock.Mock(side_effect=error)
        with mock.patch.dict(sys.modules, {'response_decode': module}):
            with self.assertRaises(RuntimeError) as caught:
                observer('codex', events_of_size(17))
        self.assertIs(caught.exception, error)


if __name__ == '__main__':
    unittest.main()
