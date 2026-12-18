import ctypes
import sys
import unittest
from unittest import mock

import call_cost


CAP = call_cost._COST_LIMIT


def frame(costs, calls, **pulse):
    pulse['costs'] = costs
    return {'revision': 1, 'calls': calls, 'pulse': pulse}


class CostBufferTests(unittest.TestCase):
    def test_batches_share_storage_and_tail_has_exact_length(self):
        costs = [None] + list(range(600)) + [None]
        records = []

        def native(prior, n, array):
            records.append((prior, n, ctypes.addressof(array), tuple(array)))
            return prior + sum(array)

        with mock.patch('native_metrics._load', return_value={'ccc_cost_sum': native}):
            result = call_cost.previous_total(frame(costs, 600, prior_cost=7))
        self.assertEqual(result, 7 + sum(range(600)))
        self.assertEqual([r[1] for r in records], [256, 256, 88])
        self.assertEqual(len({r[2] for r in records}), 1)
        self.assertEqual([len(r[3]) for r in records], [256, 256, 88])
        self.assertEqual(tuple(v for r in records for v in r[3]), tuple(range(600)))
        self.assertEqual([r[0] for r in records],
                         [7, 7 + sum(range(256)), 7 + sum(range(512))])

    def test_native_return_values_are_consumed(self):
        records = []
        replies = iter([123, 456, 789])

        def native(prior, n, array):
            records.append((prior, n))
            return next(replies)

        with mock.patch('native_metrics._load', return_value={'ccc_cost_sum': native}):
            result = call_cost.previous_total(frame([1] * 600, 600, prior_cost=5))
        self.assertEqual(result, 789)
        self.assertEqual(records, [(5, 256), (123, 256), (456, 88)])

    def test_late_failures_restart_python_sum(self):
        bad_replies = [None, True, 1.0, '1', -2, CAP + 1, ctypes.c_int64(1)]
        for reply in bad_replies + [RuntimeError('native failure')]:
            with self.subTest(reply=reply):
                records = []

                def native(prior, n, array):
                    records.append((prior, n))
                    if len(records) == 1:
                        return 1234
                    if isinstance(reply, Exception):
                        raise reply
                    return reply

                costs = [None] + [2] * 300 + [None, 0]
                with mock.patch('native_metrics._load',
                                return_value={'ccc_cost_sum': native}):
                    result = call_cost.previous_total(frame(costs, 301, prior_cost=7))
                self.assertEqual(result, 607)
                self.assertEqual(records, [(7, 256), (1234, 45)])

    def test_minus_one_is_authoritative(self):
        for replies, expected_calls in [([-1], 1), ([256, -1], 2)]:
            with self.subTest(replies=replies):
                native = mock.Mock(side_effect=replies)
                with mock.patch('native_metrics._load',
                                return_value={'ccc_cost_sum': native}):
                    result = call_cost.previous_total(frame([1] * 600, 600))
                self.assertEqual(result, -1)
                self.assertEqual(native.call_count, expected_calls)

    def test_count_and_value_validation_precedes_dispatch(self):
        class IntSubclass(int):
            pass

        cases = [frame([1] * 256 + [bad], 257)
                 for bad in [-1, True, 1.0, '1', IntSubclass(1), CAP + 1]]
        cases += [frame([1] * 300, 299), frame([None, 0], 2),
                  frame([1], 1, measured_cost_calls=2),
                  frame([1], 1, prior_cost=CAP + 1),
                  frame([1], 1, prior_cost=True),
                  frame([1], 1, prior_cost=-1)]
        with mock.patch('native_metrics._load') as load:
            results = [call_cost.previous_total(case) for case in cases]
        self.assertEqual(results, [-1] * len(cases))
        load.assert_not_called()

    def test_measured_overrides_and_zero_values(self):
        native = mock.Mock(side_effect=lambda prior, n, array: prior + sum(array))
        cases = [frame([None, 0, 2], 2, prior_cost=3),
                 frame([None, 0, 2], 9, prior_cost=3, measured_cost_calls=9),
                 frame([None, 0, 2], 0, prior_cost=3, measured_cost_calls=0),
                 frame([0], 1, measured_cost_calls=True)]
        with mock.patch('native_metrics._load', return_value={'ccc_cost_sum': native}):
            results = [call_cost.previous_total(case) for case in cases]
        self.assertEqual(results, [5, 5, 5, 0])
        self.assertEqual(native.call_count, 4)

    def test_empty_missing_and_revision_defaults(self):
        cases = [(frame([], 0), 0), (frame([None, None], 0, prior_cost=CAP), CAP),
                 (frame([], 3, measured_cost_calls=3, prior_cost=8), 8),
                 (frame([], 1), -1), ({'revision': 1, 'calls': 0}, 0),
                 ({'revision': 1, 'calls': 0, 'pulse': None}, 0),
                 ({'revision': 2, 'calls': 0}, -1), ({}, -1)]
        with mock.patch('native_metrics._load') as load:
            results = [call_cost.previous_total(case) for case, _ in cases]
        self.assertEqual(results, [expected for _, expected in cases])
        load.assert_not_called()

    def test_cap_and_batch_boundaries(self):
        records = []

        def native(prior, n, array):
            records.append(n)
            total = prior + sum(array)
            return total if total <= CAP else -1

        cases = [(frame([CAP, None, 0], 2), CAP),
                 (frame([CAP, 1], 2), -1),
                 (frame([0], 1, prior_cost=CAP), CAP),
                 (frame([1], 1, prior_cost=CAP), -1)]
        cases += [(frame([0] * n, n), 0) for n in [255, 256, 257]]
        with mock.patch('native_metrics._load', return_value={'ccc_cost_sum': native}):
            results = [call_cost.previous_total(case) for case, _ in cases]
        self.assertEqual(results, [expected for _, expected in cases])
        self.assertEqual(records, [2, 2, 1, 1, 255, 256, 256, 1])

    def test_old_missing_and_throwing_library(self):
        for functions in [None, {}, {'ccc_cost_sum': None}, {'ccc_cost_sum': 42}]:
            with self.subTest(functions=functions):
                with mock.patch('native_metrics._load', return_value=functions):
                    result = call_cost.previous_total(frame([None, 2, 0], 2, prior_cost=3))
                self.assertEqual(result, 5)
        with mock.patch('native_metrics._load', side_effect=OSError('missing')):
            result = call_cost.previous_total(frame([CAP, 1], 2))
        self.assertEqual(result, -1)
        with mock.patch.dict(sys.modules, {'native_metrics': None}):
            result = call_cost.previous_total(frame([2], 1, prior_cost=3))
        self.assertEqual(result, 5)

    def test_nonlists_keep_iterable_semantics_without_native(self):
        class ListSubclass(list):
            pass

        costs_cases = [(None, 0, 2), iter([None, 0, 2]),
                       (v for v in [None, 0, 2]), ListSubclass([None, 0, 2])]
        with mock.patch('native_metrics._load') as load:
            results = [call_cost.previous_total(frame(costs, 2, prior_cost=3))
                       for costs in costs_cases]
            override = call_cost.previous_total(
                frame((v for v in [None, 0, 2]), 9, measured_cost_calls=9))
        self.assertEqual(results, [5] * len(costs_cases))
        self.assertEqual(override, 2)
        load.assert_not_called()

    def test_generator_is_exhausted_before_validation(self):
        visited = []

        def readings():
            for value in [-1, None, 2]:
                visited.append(value)
                yield value

        with mock.patch('native_metrics._load') as load:
            result = call_cost.previous_total(frame(readings(), 2))
        self.assertEqual(result, -1)
        self.assertEqual(visited, [-1, None, 2])
        load.assert_not_called()

    def test_generator_errors_are_preserved(self):
        def readings():
            yield -1
            raise ValueError('iteration failed')

        with mock.patch('native_metrics._load') as load:
            with self.assertRaisesRegex(ValueError, 'iteration failed'):
                call_cost.previous_total(frame(readings(), 1))
            with self.assertRaises(TypeError):
                call_cost.previous_total(frame(None, 0))
        load.assert_not_called()


if __name__ == '__main__':
    unittest.main()
