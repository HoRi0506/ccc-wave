import unittest
from unittest.mock import Mock, call, patch

import cache_report as report_module
from cache_report import cache_report


def _native():
    native = Mock()
    native.available.return_value = True
    native.count.side_effect = lambda value: (
        value if type(value) is int and 0 <= value <= report_module.LIMIT else -1
    )
    return native


class Report(unittest.TestCase):
    def test_weighted_and_unknown(self):
        summary = cache_report([[[10,0,0],None],[[30,10,None],[100,0,-40]]])
        self.assertEqual(summary['codex'],dict(input=40,cached=10,percent=25.0))
        self.assertEqual(summary['claude']['percent'],0)
        for bad in [[10,11,None],[None,None,None],[True,0,0]]:
            result = cache_report([[bad,[10,5,-1]]])
            self.assertIsNone(result['codex'])
            self.assertEqual(result['claude']['percent'],50)
        self.assertIsNone(cache_report([None])['claude'])

    def test_native_call_shape_and_no_mutation(self):
        native = _native()
        native.sum_columns.side_effect = [(40, 10), (100, 0)]
        saving = object()
        rows = [[[10, 0, saving], None], [[30, 10, None], [100, 0, -40]]]
        before = [
            [None if slot is None else slot[:] for slot in summary]
            for summary in rows
        ]
        with patch.object(report_module, 'native_metrics', native):
            with patch.object(report_module, '_summarize_python') as oracle:
                result = cache_report(rows)
                oracle.assert_not_called()
        self.assertEqual(result, {
            'codex': dict(input=40, cached=10, percent=25.0),
            'claude': dict(input=100, cached=0, percent=0.0),
        })
        self.assertEqual(native.sum_columns.call_args_list, [
            call([(10, -1, 0, -2), (30, -1, 10, -2)], (0, 2)),
            call([(100, -1, 0, -2)], (0, 2)),
        ])
        self.assertEqual(native.count.call_args_list, [
            call(10), call(0), call(30), call(10), call(100), call(0),
        ])
        self.assertEqual(rows, before)

    def test_unavailable_native_uses_python(self):
        unavailable = _native()
        unavailable.available.return_value = False
        for native in (None, unavailable):
            with self.subTest(native=native):
                with patch.object(report_module, 'native_metrics', native):
                    result = cache_report([[[3, 1, None], None]])
                self.assertEqual(result['codex'], dict(
                    input=3, cached=1, percent=33.33
                ))
                self.assertIsNone(result['claude'])
        unavailable.count.assert_not_called()
        unavailable.sum_columns.assert_not_called()

    def test_native_failures_use_python(self):
        for method in ('available', 'count', 'sum_columns'):
            with self.subTest(method=method):
                native = _native()
                getattr(native, method).side_effect = RuntimeError('unavailable')
                with patch.object(report_module, 'native_metrics', native):
                    result = cache_report([[[10, 5, None], None]])
                self.assertEqual(result['codex'], dict(
                    input=10, cached=5, percent=50.0
                ))

    def test_malformed_native_results_use_python(self):
        malformed = [
            None, [10, 5], (), (10,), (10, 5, 0), 'bad',
            (True, 0), (10, False), (10.0, 5), (10, 5.0),
            (-1, 5), (10, -1), (10, 11),
            (report_module.LIMIT + 1, 0),
            (report_module.LIMIT, report_module.LIMIT + 1),
        ]
        for returned in malformed:
            with self.subTest(returned=returned):
                native = _native()
                native.sum_columns.return_value = returned
                with patch.object(report_module, 'native_metrics', native):
                    with patch.object(
                        report_module, '_summarize_python',
                        wraps=report_module._summarize_python,
                    ) as oracle:
                        result = cache_report([[[10, 5, None], None]])
                        self.assertTrue(oracle.called)
                self.assertEqual(result['codex'], dict(
                    input=10, cached=5, percent=50.0
                ))
                native.sum_columns.assert_called_once()

    def test_native_overflow_preserves_all_counts(self):
        limit = report_module.LIMIT
        for cached, returned in ((0, (-1, limit)), (1, (-1, -1))):
            with self.subTest(cached=cached):
                native = _native()
                native.sum_columns.return_value = returned
                rows = [[[limit, limit, None], None], [[1, cached, None], None]]
                with patch.object(report_module, 'native_metrics', native):
                    result = cache_report(rows)
                self.assertEqual(result['codex'], dict(
                    input=limit + 1, cached=limit + cached,
                    percent=round(100 * (limit + cached) / (limit + 1), 2),
                ))
                native.sum_columns.assert_called_once_with([
                    (limit, -1, limit, -2), (1, -1, cached, -2),
                ], (0, 2))

    def test_native_unknown_counts_keep_providers_independent(self):
        for bad in (
            [True, 0, None], [None, 0, None], [10, None, None],
            [10, True, None], [report_module.LIMIT + 1, 0, None],
        ):
            with self.subTest(bad=bad):
                native = _native()
                native.sum_columns.side_effect = [(-1, -1), (10, 5)]
                with patch.object(report_module, 'native_metrics', native):
                    result = cache_report([[bad, [10, 5, None]]])
                self.assertIsNone(result['codex'])
                self.assertEqual(result['claude'], dict(
                    input=10, cached=5, percent=50.0
                ))
                first_rows = native.sum_columns.call_args_list[0].args[0]
                self.assertTrue(first_rows[0][0] == -1 or first_rows[0][2] == -1)

    def test_cached_exceeds_input_per_row(self):
        rows = [[[10, 11, None], None], [[100, 0, None], None]]
        self.assertIsNone(cache_report(rows)['codex'])
        rows[0][1] = [10, 5, -1]
        result = cache_report(rows)
        self.assertIsNone(result['codex'])
        self.assertEqual(result['claude'], dict(input=10, cached=5, percent=50.0))

    def test_cached_exceeds_input_guard_precedes_native_sum(self):
        native = _native()
        native.sum_columns.return_value = (110, 11)
        with patch.object(report_module, 'native_metrics', native):
            result = cache_report([
                [[10, 11, None], None], [[100, 0, None], None],
            ])
        self.assertIsNone(result['codex'])
        native.sum_columns.assert_not_called()

    def test_native_zero_and_missing(self):
        native = _native()
        native.sum_columns.return_value = (0, 0)
        with patch.object(report_module, 'native_metrics', native):
            self.assertEqual(cache_report([[[0, 0, object()], None]]), {
                'codex': dict(input=0, cached=0, percent=None), 'claude': None,
            })
            native.sum_columns.assert_called_once_with([(0, -1, 0, -2)], (0, 2))
            native.sum_columns.reset_mock()
            for rows in ([], [[None, None]]):
                self.assertEqual(cache_report(rows), dict(codex=None, claude=None))
            native.sum_columns.assert_not_called()

    def test_malformed_shapes(self):
        native = _native()
        native.sum_columns.return_value = (10, 5)
        with patch.object(report_module, 'native_metrics', native):
            for bad in ((), [10, 5], [10, 5, None, None], (10, 5, None), {}):
                result = cache_report([[bad, [10, 5, None]]])
                self.assertIsNone(result['codex'])
                self.assertEqual(result['claude']['percent'], 50.0)
            native.available.reset_mock()
            for rows in (None, (), [None], [[]], [[None] * 3], [(None, None)]):
                self.assertEqual(cache_report(rows), dict(codex=None, claude=None))
            native.available.assert_not_called()
