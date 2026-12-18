import ctypes
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import cache_diagnosis
from batch_counts import bind
from cache_diagnosis import diagnose
from acceptance.repeat_metrics import summarize


class CacheDiagnosis(unittest.TestCase):
    def test_unknown_and_zero(self):
        self.assertIsNone(diagnose(None))
        for invalid in [-1, 6, True]:
            self.assertIsNone(diagnose(dict(input=8, cached=3, written=invalid)))
        self.assertEqual(diagnose(dict(input=8, cached=0)),
                         dict(state='unknown_writes', uncached=8, fresh=None))
        self.assertEqual(diagnose(dict(input=8, cached=0, written=0))['state'], 'uncached')
        self.assertEqual(diagnose(dict(input=0, cached=0))['state'], 'empty')

    def test_write_only_and_reuse(self):
        self.assertEqual(diagnose(dict(input=4515, cached=0, written=4513)),
                         dict(state='write_only', uncached=4515, fresh=2))
        self.assertEqual(diagnose(dict(input=4514, cached=4147, written=365)),
                         dict(state='reused', uncached=367, fresh=2))

    def test_weighted_usage(self):
        self.assertEqual(summarize([(20, 0, None, 0), (80, 50, 9, 1)]),
                         dict(calls=2, inputs=100, cached=50, hit=50, peak=9,
                              missing=1, survivors=1))
        self.assertIsNone(summarize([(0, 0, None, 0)])['hit'])
        with self.assertRaises(ValueError):
            summarize([])


class Detail(ctypes.Structure):
    _fields_ = [(name, ctypes.c_int64) for name in ('state', 'uncached', 'fresh')]


def adapter_count(value):
    return value if type(value) is int and 0 <= value <= 10**12 else -1


class NativeCacheDiagnosis(unittest.TestCase):
    def setUp(self):
        self.scalar = Mock(return_value=None)
        self.load = Mock(return_value={})
        patcher = patch.multiple(cache_diagnosis, call=self.scalar,
                                 count=adapter_count, _load=self.load)
        patcher.start()
        self.addCleanup(patcher.stop)

    def install_detail(self, result, restype=Detail):
        function = Mock(return_value=result)
        function.restype = restype
        self.load.return_value = {'ccc_cache_detail': function}
        return function

    def test_detail_states_counts_and_absent_writes_without_scalar(self):
        cases = [
            (dict(input=0, cached=0, written=0), 0, 0, 0, 'empty'),
            (dict(input=0, cached=0), 0, 0, -2, 'empty'),
            (dict(input=10, cached=1), 1, 9, -2, 'reused'),
            (dict(input=10, cached=1, written=9), 1, 9, 0, 'reused'),
            (dict(input=10, cached=0), 2, 10, -2, 'unknown_writes'),
            (dict(input=10, cached=0, written=None), 2, 10, -2, 'unknown_writes'),
            (dict(input=10, cached=0, written=8), 3, 10, 2, 'write_only'),
            (dict(input=10, cached=0, written=0), 4, 10, 10, 'uncached'),
            (dict(input=10**12, cached=10**12, written=0), 1, 0, 0, 'reused'),
            (dict(input=10**12, cached=0, written=10**12), 3, 10**12, 0, 'write_only'),
        ]
        for row, state, uncached, fresh, label in cases:
            with self.subTest(row=row):
                function = self.install_detail(Detail(state, uncached, fresh))
                self.assertEqual(diagnose(row), dict(
                    state=label, uncached=uncached, fresh=None if fresh == -2 else fresh))
                function.assert_called_once_with(
                    row['input'], row['cached'],
                    -2 if row.get('written') is None else row['written'])
        self.scalar.assert_not_called()

    def test_invalid_detail_and_argument_normalization(self):
        for row in [
            dict(input=-1, cached=0),
            dict(input=True, cached=0),
            dict(input=10**12 + 1, cached=0),
            dict(input=8, cached=9),
            dict(input=8, cached=True),
            dict(input=8, cached=3, written=True),
            dict(input=8, cached=3, written=-2),
            dict(input=8, cached=3, written=6),
            {},
        ]:
            with self.subTest(row=row):
                function = self.install_detail(Detail(-1, -1, -1))
                self.assertIsNone(diagnose(row))
                function.assert_called_once_with(
                    adapter_count(row.get('input')), adapter_count(row.get('cached')),
                    -2 if row.get('written') is None else adapter_count(row['written']))
        self.scalar.assert_not_called()
        self.assertIsNone(diagnose(None))
        class DictSubclass(dict):
            pass
        self.assertIsNone(diagnose(DictSubclass(input=8, cached=3)))

    def test_malformed_detail_falls_back_to_scalar(self):
        row = dict(input=8, cached=3, written=1)
        self.scalar.return_value = 1
        malformed = [
            (None, Detail),
            (object(), Detail),
            (SimpleNamespace(state=1, uncached=5, fresh=4), Detail),
            (Detail(5, 5, 4), Detail),
            (Detail(-1, -1, 0), Detail),
            (Detail(1, -1, 4), Detail),
            (Detail(1, 10**12 + 1, 4), Detail),
            (Detail(1, 5, 6), Detail),
            (Detail(1, 5, -2), Detail),
            (Detail(1, 5, -1), Detail),
            (Detail(1, 5, 3), Detail),
            (Detail(1, 4, 3), Detail),
            (SimpleNamespace(state=True, uncached=5, fresh=4), SimpleNamespace),
            (SimpleNamespace(state=1, uncached=5.0, fresh=4), SimpleNamespace),
            (SimpleNamespace(state=1, uncached=5, fresh=False), SimpleNamespace),
            (SimpleNamespace(state=1, uncached=5), SimpleNamespace),
        ]
        for result, restype in malformed:
            with self.subTest(result=result):
                self.scalar.reset_mock()
                self.install_detail(result, restype)
                self.assertEqual(diagnose(row),
                                 dict(state='reused', uncached=5, fresh=4))
                self.scalar.assert_called_once_with('ccc_cache', 8, 3, 1)

    def test_missing_write_requires_native_missing_fresh(self):
        self.install_detail(Detail(2, 8, 0))
        self.assertEqual(diagnose(dict(input=8, cached=0)),
                         dict(state='unknown_writes', uncached=8, fresh=None))
        self.scalar.assert_called_once_with('ccc_cache', 8, 0, -2)

    def test_absent_export_uses_existing_scalar(self):
        self.scalar.return_value = 1
        self.assertEqual(diagnose(dict(input=8, cached=3)),
                         dict(state='reused', uncached=5, fresh=None))
        self.scalar.assert_called_once_with('ccc_cache', 8, 3, -2)

    def test_old_and_missing_adapter_compatibility(self):
        row = dict(input=8, cached=0, written=6)
        expected = dict(state='write_only', uncached=8, fresh=2)
        self.scalar.return_value = 3
        with patch.object(cache_diagnosis, '_load', None):
            self.assertEqual(diagnose(row), expected)
        self.scalar.assert_called_once_with('ccc_cache', 8, 0, 6)
        with patch.multiple(cache_diagnosis, _load=None, call=None, count=None):
            self.assertEqual(diagnose(row), expected)
            self.assertIsNone(diagnose(dict(input=8, cached=3, written=-2)))
        self.load.assert_not_called()

    def test_native_exceptions_fall_back(self):
        row = dict(input=8, cached=3, written=1)
        expected = dict(state='reused', uncached=5, fresh=4)
        for source in ('load', 'detail'):
            with self.subTest(source=source):
                self.load.side_effect = None
                function = self.install_detail(Detail(1, 5, 4))
                if source == 'load':
                    self.load.side_effect = RuntimeError('unavailable')
                else:
                    function.side_effect = RuntimeError('unavailable')
                self.assertEqual(diagnose(row), expected)

    def test_malformed_scalar_and_scalar_exceptions_use_python(self):
        row = dict(input=8, cached=3, written=1)
        expected = dict(state='reused', uncached=5, fresh=4)
        for result in (None, True, 5, -2, 'reused'):
            with self.subTest(result=result):
                self.scalar.return_value = result
                self.assertEqual(diagnose(row), expected)
        self.scalar.side_effect = RuntimeError('unavailable')
        self.assertEqual(diagnose(row), expected)

    def test_detail_binding_is_optional_and_independent(self):
        detail = Mock()
        report = Mock()
        functions = {}
        bind(SimpleNamespace(ccc_cache_detail=detail, ccc_sum_batch=object(),
                             ccc_report_pairs=report), functions, ctypes)
        self.assertIs(functions['ccc_cache_detail'], detail)
        self.assertIs(functions['ccc_report_pairs'], report)
        self.assertNotIn('ccc_sum_batch', functions)
        self.assertEqual(detail.argtypes, [ctypes.c_int64] * 3)
        self.assertEqual(detail.restype._fields_,
                         [(name, ctypes.c_int64) for name in ('state', 'uncached', 'fresh')])
        functions = {}
        batch = Mock()
        bind(SimpleNamespace(ccc_cache_detail=object(), ccc_sum_batch=batch),
             functions, ctypes)
        self.assertNotIn('ccc_cache_detail', functions)
        self.assertIs(functions['ccc_sum_batch'], batch)
