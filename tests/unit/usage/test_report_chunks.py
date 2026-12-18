import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "wave" / "usage"))
import cache_report as report


def native_sum(rows, columns):
    if any(row[index] < 0 for row in rows for index in columns):
        return (-1, -1)
    return tuple(sum(row[index] for row in rows) for index in columns)


def python_report(rows):
    return {
        name: report._summarize_python(row[index] for row in rows)
        for index, name in enumerate(report.PROVIDERS)
    }


class ReportChunkTests(unittest.TestCase):
    def setUp(self):
        self.native = Mock()
        self.native.available.return_value = True
        self.native.count.side_effect = (
            lambda value: value if report._is_count(value) else -1
        )
        self.native.sum_columns.side_effect = native_sum
        patcher = patch.object(report, "native_metrics", self.native)
        patcher.start()
        self.addCleanup(patcher.stop)

    def assert_chunks(self, rows):
        expected_calls = []
        expected_counts = []
        for index in range(2):
            slots = [row[index] for row in rows if row[index] is not None]
            for offset in range(0, len(slots), 256):
                chunk = slots[offset:offset + 256]
                expected_calls.append(call([
                    (slot[0], -1, slot[1], -2) for slot in chunk
                ], (0, 2)))
            for slot in slots:
                expected_counts.extend((call(slot[0]), call(slot[1])))
        self.assertEqual(self.native.sum_columns.call_args_list, expected_calls)
        self.assertEqual(self.native.count.call_args_list, expected_counts)
        chunks = [entry.args[0] for entry in self.native.sum_columns.call_args_list]
        self.assertTrue(all(type(chunk) is list and len(chunk) <= 256 for chunk in chunks))
        self.assertEqual(len({id(chunk) for chunk in chunks}), len(chunks))

    def test_boundaries_and_fresh_unchanged_native_lists(self):
        for size in (0, 1, 255, 256, 257, 513, 769):
            with self.subTest(size=size):
                self.native.reset_mock()
                rows = [
                    [[index + 1, index // 2, "ignored"], [9, 4, None]]
                    for index in range(size)
                ]
                self.assertEqual(report.cache_report(rows), python_report(rows))
                self.assert_chunks(rows)

    def test_missing_slots_do_not_occupy_chunk_positions(self):
        rows = [
            [None if index % 3 == 0 else [index + 1, index // 2, None],
             None if index % 4 == 0 else [17, 3, None]]
            for index in range(1031)
        ]
        with patch.object(report, "_summarize_python", wraps=report._summarize_python) as fallback:
            result = report.cache_report(rows)
            fallback.assert_not_called()
        self.assertEqual(result, python_report(rows))
        self.assert_chunks(rows)

    def test_exact_totals_and_rounding_across_chunks(self):
        rows = [
            [[1_000_000_007 + index, 333_333_331 + index, object()], [0, 0, None]]
            for index in range(769)
        ]
        expected = python_report(rows)
        with patch.object(report, "_summarize_python", wraps=report._summarize_python) as fallback:
            self.assertEqual(report.cache_report(rows), expected)
            fallback.assert_not_called()
        self.assertEqual(expected["claude"], dict(input=0, cached=0, percent=None))
        self.assert_chunks(rows)

    def test_native_unknown_counts_keep_providers_independent(self):
        bad_slots = [
            [True, 0, None], [None, 0, None], [report.LIMIT + 1, 0, None],
            [-1, -2, None], [1.0, 0, None], [10, True, None],
            [10, None, None], [report.LIMIT + 2, report.LIMIT + 1, None],
            [10, -1, None], [10, 1.0, None],
        ]
        for slot in bad_slots:
            with self.subTest(slot=slot):
                self.native.reset_mock()
                self.native.sum_columns.side_effect = [(-1, -1), (10, 5)]
                rows = [[slot, [10, 5, None]]]
                with patch.object(report, "_summarize_python", wraps=report._summarize_python) as fallback:
                    result = report.cache_report(rows)
                    self.assertEqual(fallback.call_count, 1)
                self.assertEqual(result, {"codex": None, "claude": dict(input=10, cached=5, percent=50.0)})
                first = self.native.sum_columns.call_args_list[0].args[0][0]
                self.assertTrue(first[0] == -1 or first[2] == -1)
                self.assertEqual(self.native.sum_columns.call_count, 2)

    def test_invalid_shapes_and_cached_greater_than_input(self):
        for slot in ([5, 6, None], [1, 0], (1, 0, None), "bad", 1):
            with self.subTest(slot=slot):
                self.native.reset_mock()
                result = report.cache_report([[slot, [10, 5, None]]])
                self.assertIsNone(result["codex"])
                self.assertEqual(result["claude"]["input"], 10)
                self.assertEqual(self.native.count.call_args_list, [call(10), call(5)])
                self.native.sum_columns.assert_called_once_with([(10, -1, 5, -2)], (0, 2))

    def test_corrupt_or_raising_last_chunk_replays_entire_provider(self):
        bad_results = (
            None, [1, 0], (1,), (True, 0), (1.0, 0), (-1, -1),
            (report.LIMIT + 1, 0), (1, 2), RuntimeError("last chunk"),
        )
        rows = [[[7, 3, None], [10, 5, None] if index == 0 else None] for index in range(513)]
        expected = python_report(rows)
        for bad in bad_results:
            with self.subTest(bad=bad):
                self.native.reset_mock()

                def sum_with_bad_tail(chunk, columns):
                    if self.native.sum_columns.call_count == 3:
                        if isinstance(bad, Exception):
                            raise bad
                        return bad
                    return native_sum(chunk, columns)

                self.native.sum_columns.side_effect = sum_with_bad_tail
                with patch.object(report, "_summarize_python", wraps=report._summarize_python) as fallback:
                    self.assertEqual(report.cache_report(rows), expected)
                    self.assertEqual(fallback.call_count, 1)
                self.assertEqual(
                    [len(entry.args[0]) for entry in self.native.sum_columns.call_args_list],
                    [256, 256, 1, 1],
                )

    def test_chunk_and_cumulative_limits_replay_with_python_big_ints(self):
        cases = (
            (513, report.LIMIT // 300, [256, 256, 1]),
            (513, report.LIMIT, [256, 1]),
            (10001, report.LIMIT, [256, 1]),
        )
        for size, total, sizes in cases:
            with self.subTest(size=size, total=total):
                self.native.reset_mock()
                rows = [
                    [[total, total // 2, None], [10, 5, None] if index == 0 else None]
                    for index in range(size)
                ]
                expected = python_report(rows)
                with patch.object(report, "_summarize_python", wraps=report._summarize_python) as fallback:
                    self.assertEqual(report.cache_report(rows), expected)
                    self.assertEqual(fallback.call_count, 1)
                self.assertEqual(expected["codex"]["input"], size * total)
                self.assertEqual(
                    [len(entry.args[0]) for entry in self.native.sum_columns.call_args_list], sizes
                )
        self.assertGreater(size * total, 2 ** 53)

    def test_unavailable_or_raising_native_replays_original_rows(self):
        rows = [[[8, 3, None], [10, 5, None]] for _ in range(257)]
        expected = python_report(rows)
        for available in (False, 1, None, RuntimeError("unavailable")):
            with self.subTest(available=available):
                self.native.reset_mock()
                self.native.available.side_effect = available if isinstance(available, Exception) else None
                self.native.available.return_value = available
                self.assertEqual(report.cache_report(rows), expected)
                self.native.count.assert_not_called()
        with patch.object(report, "native_metrics", None):
            self.assertEqual(report.cache_report(rows), expected)

    def test_malformed_outer_never_enters_native_or_python(self):
        for rows in (None, (), [None], [[None]], [(None, None)], [[None, None], []]):
            with self.subTest(rows=rows):
                self.native.reset_mock()
                with patch.object(report, "_summarize_python") as fallback:
                    self.assertEqual(report.cache_report(rows), {"codex": None, "claude": None})
                    fallback.assert_not_called()
                self.native.available.assert_not_called()


if __name__ == "__main__":
    unittest.main()
