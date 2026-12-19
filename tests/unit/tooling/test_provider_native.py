import ctypes
import importlib
import sys
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest import mock


LIMIT = 10**12
PACKED = ("input", "cached", "output", "cache_write")


class Counts(ctypes.Structure):
    _fields_ = [(name, ctypes.c_int64) for name in ("input", "output", "cached", "written")]


def usage(**updates):
    result = dict(input=10, cached=2, output=3, cache_write=1)
    result.update(updates)
    return result


@contextmanager
def isolated_report():
    names = ("cache_report", "cache_usage", "cache_delta", "native_metrics", "batch_counts")
    root = Path(__file__).resolve().parents[3] / "tools" / "cache_analysis"
    with mock.patch.dict(sys.modules), mock.patch.object(sys, "path", [str(root)] + sys.path):
        for name in names:
            sys.modules.pop(name, None)
        yield importlib.import_module("cache_report")


def native(replies=None, counts=Counts, fail=False):
    calls = []

    def function(n, pointer):
        cells = list(pointer[: n * 4])
        calls.append((n, cells))
        function.addresses.append(ctypes.cast(pointer, ctypes.c_void_p).value)
        if fail:
            raise RuntimeError("native failure")
        if replies is not None:
            return replies[len(calls) - 1]
        rows = [cells[index : index + 4] for index in range(0, len(cells), 4)]
        values = (
            sum(row[0] for row in rows), sum(row[2] for row in rows),
            sum(row[1] for row in rows),
            -1 if any(row[3] == -1 for row in rows) else sum(row[3] for row in rows),
        )
        bad = any(
            not (0 <= i <= LIMIT and 0 <= c <= LIMIT and 0 <= o <= LIMIT
                 and -1 <= w <= LIMIT and c + max(w, 0) <= i)
            for i, c, o, w in rows
        )
        return counts(*((-1,) * 4 if bad or max(values) > LIMIT else values))

    function.restype = counts
    function.addresses = []
    return function, calls


class ProviderNativeTests(unittest.TestCase):
    def setUp(self):
        context = isolated_report()
        self.report = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)

    def run_provider(self, rows, loaded):
        options = {"side_effect": loaded} if isinstance(loaded, Exception) else {"return_value": loaded}
        with mock.patch.object(self.report.cache_usage.native_metrics, "_load", **options):
            return self.report.by_provider(
                {"provider": "p", "usage": row} for row in rows
            )

    def replay(self, rows, loaded):
        expected = self.report._by_provider_python(rows)
        with mock.patch.object(
            self.report, "_by_provider_python", wraps=self.report._by_provider_python
        ) as replay:
            result = self.run_provider(rows, loaded)
        replay.assert_called_once_with(rows)
        self.assertTrue(all(a is b for a, b in zip(replay.call_args[0][0], rows)))
        self.assertEqual(result, {"p": expected})
        return result

    def test_chunks_and_distinct_replies(self):
        rows = [usage(input=1000 + i, cached=i % 7, output=i % 11, cache_write=i % 5)
                for i in range(513)]
        replies = [Counts(LIMIT, 11, 2, 3), Counts(LIMIT, 17, 4, 5), Counts(LIMIT, 23, 6, 7)]
        function, calls = native(replies)
        expected = self.report.cache_usage._summary(3 * LIMIT, 12, 51)
        expected.update(missing=0, writes=15,
                        write_share=self.report.cache_delta.write_share(3 * LIMIT, 15))
        with mock.patch.object(self.report, "_by_provider_python", side_effect=AssertionError):
            result = self.run_provider(rows, {"ccc_provider_usage": function})
        self.assertEqual(result, {"p": expected})
        self.assertEqual([n for n, _ in calls], [256, 256, 1])
        self.assertEqual([cell for _, cells in calls for cell in cells],
                         [row[field] for row in rows for field in PACKED])
        self.assertEqual(len(set(function.addresses)), 1)
        self.assertIs(function.restype, Counts)
        self.assertFalse(hasattr(function, "argtypes"))

    def test_unknown_writes_are_sticky_and_absence_is_valid(self):
        rows = [usage() for _ in range(513)]
        rows[0].pop("cache_write")
        rows[256]["cache_write"] = None
        expected = self.report._by_provider_python(rows)
        function, calls = native()
        with mock.patch.object(self.report, "_by_provider_python", side_effect=AssertionError):
            result = self.run_provider(rows, {"ccc_provider_usage": function})
        self.assertEqual(result, {"p": expected})
        self.assertIsNone(result["p"]["writes"])
        self.assertEqual(result["p"]["missing"], 0)
        self.assertEqual(calls[0][1][3], -1)
        self.assertEqual(calls[1][1][3], -1)

    def test_late_invalid_replays_entire_provider(self):
        rows = [usage() for _ in range(513)]
        rows[-1]["cached"] = 11
        function, calls = native()
        result = self.replay(rows, {"ccc_provider_usage": function})
        self.assertEqual(result["p"]["missing"], 1)
        self.assertEqual([n for n, _ in calls], [256, 256, 1])

    def test_unavailable_and_failing_native(self):
        rows = [usage() for _ in range(256)]
        for loaded in (None, {}, {"ccc_provider_usage": None}, RuntimeError("load failure")):
            with self.subTest(loaded=loaded):
                self.replay(rows, loaded)
        function, calls = native(fail=True)
        self.replay(rows, {"ccc_provider_usage": function})
        self.assertEqual(len(calls), 1)

    def test_unsupported_values_never_narrow_or_encode_negative_writes(self):
        cases = [None, (10, 2, 3), {}, type("Usage", (dict,), {})(usage())]
        cases.extend(usage(**{field: True}) for field in PACKED)
        cases.extend([usage(cache_write=-1), usage(cache_write=-2)])
        for field in PACKED:
            row = usage(**{field: 1 << 70})
            row["input"] = max(row["input"], row["cached"] + row["cache_write"])
            cases.append(row)
        for index, row in enumerate(cases):
            with self.subTest(index=index):
                function, calls = native()
                self.replay([row] + [usage() for _ in range(255)],
                            {"ccc_provider_usage": function})
                self.assertEqual(calls, [])

    def test_oversized_cells_reach_native_without_narrowing(self):
        for field in PACKED:
            with self.subTest(field=field):
                rows = [usage() for _ in range(256)]
                rows[17][field] = LIMIT + 1
                rows[17]["input"] = max(
                    rows[17]["input"], rows[17]["cached"] + rows[17]["cache_write"]
                )
                function, calls = native()
                self.replay(rows, {"ccc_provider_usage": function})
                self.assertEqual(len(calls), 1)
                self.assertEqual(calls[0][0], 256)
                self.assertEqual(calls[0][1][17 * 4 + PACKED.index(field)], LIMIT + 1)

    def test_malformed_replies_and_schemas_replay(self):
        class Derived(Counts):
            pass

        rows = [usage() for _ in range(256)]
        bad = [object(), (10, 3, 2, 1), Derived(10, 3, 2, 1), Counts(-1, -1, -1, -1),
               Counts(LIMIT + 1, 0, 0, 0), Counts(10, LIMIT + 1, 0, 0),
               Counts(10, 0, LIMIT + 1, 0), Counts(10, 0, 0, LIMIT + 1),
               Counts(10, -1, 0, 0), Counts(10, 0, 11, 0), Counts(10, 0, 2, 9),
               Counts(10, 0, 0, -2), Counts(10, 0, 0, -1)]
        for index, reply in enumerate(bad):
            with self.subTest(reply=index):
                function, _ = native([reply])
                self.replay(rows, {"ccc_provider_usage": function})
        rows[0]["cache_write"] = None
        function, _ = native([Counts(10, 3, 2, 1)])
        self.replay(rows, {"ccc_provider_usage": function})
        wrong = type("Wrong", (ctypes.Structure,), {"_fields_": list(reversed(Counts._fields_))})
        for schema in (None, object, wrong):
            function, calls = native()
            function.restype = schema
            self.replay(rows, {"ccc_provider_usage": function})
            self.assertEqual(calls, [])

    def test_reply_fields_require_exact_ints(self):
        class BooleanCounts(Counts):
            def __getattribute__(self, name):
                return True if name == "input" else super().__getattribute__(name)

        function, _ = native([BooleanCounts(10, 3, 2, 1)], counts=BooleanCounts)
        self.replay([usage() for _ in range(256)], {"ccc_provider_usage": function})

    def test_tuple_field_schema(self):
        counts = type("TupleCounts", (ctypes.Structure,), {"_fields_": tuple(Counts._fields_)})
        rows = [usage() for _ in range(256)]
        expected = self.report._by_provider_python(rows)
        function, calls = native(counts=counts)
        with mock.patch.object(self.report, "_by_provider_python", side_effect=AssertionError):
            self.assertEqual(self.run_provider(rows, {"ccc_provider_usage": function}), {"p": expected})
        self.assertEqual([n for n, _ in calls], [256])

    def test_threshold_one_shot_order_and_duplicates(self):
        short = [usage() for _ in range(255)]
        with mock.patch.object(self.report.cache_usage.native_metrics, "_load", side_effect=AssertionError) as load:
            result = self.report.by_provider({"provider": "p", "usage": row} for row in short)
        load.assert_not_called()
        self.assertEqual(result, {"p": self.report._by_provider_python(short)})
        rows = [usage(output=i) for i in range(257)]
        rows[-1] = rows[0]
        samples = [{"provider": "z", "usage": row} for row in rows]
        samples.insert(1, {"provider": "a", "usage": usage()})
        function, calls = native()
        with mock.patch.object(self.report.cache_usage.native_metrics, "_load",
                               return_value={"ccc_provider_usage": function}):
            result = self.report.by_provider(iter(samples))
        self.assertEqual(list(result), ["z", "a"])
        self.assertEqual([n for n, _ in calls], [256, 1])
        self.assertEqual([cell for _, cells in calls for cell in cells],
                         [row[field] for row in rows for field in PACKED])
        staged = [dict(samples[0], stage="late"), dict(samples[1], stage="early"),
                  dict(samples[0], stage="late")]
        with mock.patch.object(self.report.cache_usage.native_metrics, "_load", return_value=None):
            stages = self.report.by_stage(iter(staged))
        self.assertEqual(list(stages), ["late", "early"])
        self.assertEqual(stages["late"]["z"], self.report._by_provider_python([rows[0], rows[0]]))
