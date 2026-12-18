"""Exercise bounded native cache-write aggregation without a native library."""

import copy
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import Mock, call, patch


_SOURCE = Path(__file__).resolve().parents[3] / "wave/usage/cache_writes.py"
_SPEC = importlib.util.spec_from_file_location("cache_writes_under_test", _SOURCE)
cache_writes = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(cache_writes)
_LIMIT = 10**12


class IntSubclass(int):
    pass


class WriteChunksTests(unittest.TestCase):
    def setUp(self):
        self.python_total = cache_writes._python_write_total
        self.adapter = Mock()
        self.adapter.call.side_effect = self._merge
        self._patch("_ccc_native", self.adapter)
        self.ready = self._patch("_native_ready", Mock(return_value=True))
        self.plain = self._patch("_plain_rows", Mock(return_value=True))
        self.chunks = self._patch(
            "_native_write_sum", Mock(side_effect=self._chunk_sum)
        )

    def _patch(self, name, value):
        patcher = patch.object(cache_writes, name, value)
        result = patcher.start()
        self.addCleanup(patcher.stop)
        return result

    def _chunk_sum(self, samples):
        self.assertLessEqual(len(samples), 256)
        return (self.python_total(samples),)

    def _merge(self, name, total, partial):
        self.assertEqual(name, "ccc_merge_count")
        self.assertIs(type(total), int)
        self.assertIs(type(partial), int)
        merged = total + partial
        return merged if 0 <= merged <= _LIMIT else -1

    def _rows(self, size, count=1):
        return [
            {"input": count, "cached": 0, "cache_write": count, "extra": [7]}
            for _ in range(size)
        ]

    def _assert_total(self, samples, expected):
        before = copy.deepcopy(samples)
        identities = [id(sample) for sample in samples]
        result = cache_writes.write_total(samples)
        self.assertEqual(result, expected)
        if expected is not None:
            self.assertIs(type(result), int)
        self.assertEqual(samples, before)
        self.assertEqual([id(sample) for sample in samples], identities)

    def _assert_sizes(self, expected):
        self.assertEqual(
            [len(entry.args[0]) for entry in self.chunks.call_args_list], expected
        )

    def _assert_fallback(self, samples, expected):
        with patch.object(
            cache_writes, "_python_write_total", wraps=self.python_total
        ) as fallback:
            self._assert_total(samples, expected)
        fallback.assert_called_once()
        self.assertIs(fallback.call_args.args[0], samples)

    def test_256_keeps_single_native_call_on_original(self):
        samples = self._rows(256)
        with patch.object(cache_writes, "_python_write_total") as fallback:
            self._assert_total(samples, 256)
        self.chunks.assert_called_once()
        self.assertIs(self.chunks.call_args.args[0], samples)
        self.adapter.call.assert_not_called()
        fallback.assert_not_called()

    def test_chunk_boundaries_and_final_partial_slice(self):
        for size, sizes in ((257, [256, 1]), (513, [256, 256, 1]),
                            (700, [256, 256, 188])):
            with self.subTest(size=size):
                self.chunks.reset_mock()
                self.adapter.call.reset_mock()
                samples = self._rows(size)
                with patch.object(cache_writes, "_python_write_total") as fallback:
                    self._assert_total(samples, size)
                self._assert_sizes(sizes)
                total = 0
                expected_calls = []
                for partial in sizes:
                    expected_calls.append(call("ccc_merge_count", total, partial))
                    total += partial
                self.assertEqual(self.adapter.call.call_args_list, expected_calls)
                for entry in self.chunks.call_args_list:
                    self.assertIsNot(entry.args[0], samples)
                fallback.assert_not_called()

    def test_late_invalid_is_unknown_without_fallback(self):
        samples = self._rows(513)
        samples[-1]["input"] = 0
        with patch.object(cache_writes, "_python_write_total") as fallback:
            self._assert_total(samples, None)
        self._assert_sizes([256, 256, 1])
        self.assertEqual(self.adapter.call.call_count, 2)
        fallback.assert_not_called()

    def test_late_overflow_is_unknown_without_fallback(self):
        samples = self._rows(513, 0)
        samples[0].update(input=_LIMIT - 1, cache_write=_LIMIT - 1)
        samples[256].update(input=1, cache_write=1)
        samples[512].update(input=1, cache_write=1)
        with patch.object(cache_writes, "_python_write_total") as fallback:
            self._assert_total(samples, None)
        self._assert_sizes([256, 256, 1])
        self.adapter.call.assert_called_with("ccc_merge_count", _LIMIT, 1)
        fallback.assert_not_called()

    def test_exact_limit_is_known(self):
        samples = self._rows(513, 0)
        samples[0].update(input=_LIMIT - 2, cache_write=_LIMIT - 2)
        samples[256].update(input=1, cache_write=1)
        samples[512].update(input=1, cache_write=1)
        with patch.object(cache_writes, "_python_write_total") as fallback:
            self._assert_total(samples, _LIMIT)
        fallback.assert_not_called()

    def test_known_zero_is_merged(self):
        with patch.object(cache_writes, "_python_write_total") as fallback:
            self._assert_total(self._rows(513, 0), 0)
        self._assert_sizes([256, 256, 1])
        self.assertEqual(
            self.adapter.call.call_args_list, [call("ccc_merge_count", 0, 0)] * 3
        )
        fallback.assert_not_called()

    def test_merge_invalid_sentinel_is_unknown_without_fallback(self):
        self.adapter.call.side_effect = None
        self.adapter.call.return_value = -1
        with patch.object(cache_writes, "_python_write_total") as fallback:
            self._assert_total(self._rows(513), None)
        self._assert_sizes([256])
        fallback.assert_not_called()

    def test_unavailable_late_chunk_recomputes_original(self):
        self.chunks.side_effect = [(256,), None]
        self._assert_fallback(self._rows(513), 513)
        self._assert_sizes([256, 256])
        self.adapter.call.assert_called_once_with("ccc_merge_count", 0, 256)

    def test_chunk_exception_recomputes_original(self):
        self.chunks.side_effect = [(256,), RuntimeError("unavailable")]
        self._assert_fallback(self._rows(513), 513)

    def test_malformed_chunk_recomputes_original(self):
        malformed = ((), (0, 0), (True,), (-1,), (_LIMIT + 1,),
                     (IntSubclass(1),), [1], "invalid")
        for result in malformed:
            with self.subTest(result=result):
                self.chunks.side_effect = [(256,), result]
                self._assert_fallback(self._rows(513), 513)

    def test_missing_or_malformed_merge_recomputes_original(self):
        malformed = (None, True, False, 0.0, "0", -2, _LIMIT + 1,
                     IntSubclass(1), (1,), [])
        for result in malformed:
            with self.subTest(result=result):
                self.adapter.call.side_effect = [256, result]
                self._assert_fallback(self._rows(513), 513)

    def test_merge_exceptions_recompute_original(self):
        for error in (AttributeError("missing export"), RuntimeError("failed")):
            with self.subTest(error=type(error).__name__):
                self.adapter.call.side_effect = [256, error]
                self._assert_fallback(self._rows(513), 513)

    def test_unavailable_native_keeps_python_path(self):
        self.ready.return_value = False
        self._assert_fallback(self._rows(513), 513)
        self.chunks.assert_not_called()
        self.adapter.call.assert_not_called()

    def test_non_plain_rows_keep_python_path(self):
        self.plain.return_value = False
        samples = self._rows(513)
        samples[-1][1] = "ignored extra key"
        self._assert_fallback(samples, 513)
        self.chunks.assert_not_called()
        self.adapter.call.assert_not_called()


if __name__ == "__main__":
    unittest.main()
