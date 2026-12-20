"""Preserve generator exception chaining and exact-dict short circuits."""

import unittest

import reply_patterns


def legacy_tags(events):
    return bytes(1 if event.get('type') == 'turn.completed' else 0
                 for event in events)


def legacy_dicts(events):
    return all(type(event) is dict for event in events)


class EqualityStop:
    def __init__(self, log, error):
        self.log, self.error = log, error

    def __eq__(self, other):
        self.log.append(('eq', other))
        raise self.error


class TruthStop(EqualityStop):
    def __eq__(self, other):
        self.log.append(('eq', other))
        return self

    def __bool__(self):
        self.log.append(('bool',))
        raise self.error


class DictSubclass(dict):
    pass


class TurnExceptionTest(unittest.TestCase):
    def assert_stop_iteration(self, probe_type, comparison_log):
        outcomes = []
        for function in (legacy_tags, reply_patterns._turn_tags):
            with self.subTest(function=function.__name__):
                log = []
                stopped = StopIteration('comparison stopped')
                probe = probe_type(log, stopped)
                values = ('turn.completed', probe, 'turn.completed')

                def events():
                    for index, value in enumerate(values):
                        log.append(('pull', index))
                        yield {'type': value}

                with self.assertRaises(RuntimeError) as caught:
                    function(events())
                error = caught.exception
                self.assertIs(type(error), RuntimeError)
                self.assertEqual(error.args, ('generator raised StopIteration',))
                self.assertIs(error.__cause__, stopped)
                self.assertEqual(log, [('pull', 0), ('pull', 1)] + comparison_log)
                outcomes.append((type(error), error.args,
                                 type(error.__cause__), error.__cause__.args, log))
        self.assertEqual(outcomes[0], outcomes[1])

    def test_stop_iteration_during_comparison(self):
        self.assert_stop_iteration(EqualityStop, [('eq', 'turn.completed')])

    def test_stop_iteration_during_truth_conversion(self):
        self.assert_stop_iteration(TruthStop,
                                   [('eq', 'turn.completed'), ('bool',)])

    def test_dict_check_stops_at_first_non_exact_dict(self):
        for invalid in (None, [], DictSubclass()):
            for function in (legacy_dicts, reply_patterns._turn_dicts):
                with self.subTest(invalid=type(invalid), function=function.__name__):
                    pulled = []

                    def events():
                        for event in ({}, invalid):
                            pulled.append(event)
                            yield event
                        self.fail('dict check advanced past the invalid event')

                    self.assertIs(function(events()), False)
                    self.assertEqual(len(pulled), 2)
                    self.assertIs(type(pulled[0]), dict)
                    self.assertIs(pulled[1], invalid)


if __name__ == '__main__':
    unittest.main()
