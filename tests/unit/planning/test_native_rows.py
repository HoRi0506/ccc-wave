import hashlib
import os
from pathlib import Path
import struct
import sys
import tempfile
import types
import unittest
from unittest import mock

import graph_cache
import native_rows


def key(number):
    return "%064x" % number


def incremental(current, previous):
    return bytes((0, len(current), len(previous))) + b"".join(
        bytes.fromhex(value) for value in current + previous)


def analysis(index, refs, owners):
    parts = [bytes((1, len(owners), index))]
    for values in [refs] + owners:
        parts.append(struct.pack("<I", len(values)))
        parts.extend(bytes.fromhex(value) for value in values)
    return b"".join(parts)


class NativeRowsTests(unittest.TestCase):
    def setUp(self):
        self.native = mock.Mock(side_effect=lambda data, size: native_rows._oracle(data))
        self.loader = mock.Mock(return_value={"ccc_graph_rows": self.native})
        patcher = mock.patch.dict(sys.modules, {
            "native_metrics": types.SimpleNamespace(_load=self.loader)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_incremental_sets_and_current_positions(self):
        a, b, c = key(1), key(2), key(3)
        self.assertEqual(native_rows._oracle(incremental([a, b], [b, a])), 3)
        self.assertEqual(native_rows._oracle(incremental([a, b], [b, c])), 4098)
        self.assertEqual(native_rows._oracle(incremental([a], [])), 4096)
        self.assertEqual(native_rows._oracle(incremental([a], [a, b])), 4097)
        values = [key(i) for i in range(12)]
        self.assertEqual(native_rows._oracle(incremental(values, values[::-1])), 4095)
        self.assertEqual(native_rows.decision([b, a], [a, b]), (3, False))
        self.assertEqual(native_rows.decision([a], [a, b]), (1, True))

    def test_analysis_unsorted_duplicates_empty_and_self(self):
        a, b = key(1), key(2)
        data = analysis(0, [b, a, b], [[a, b], [b, b], [], [a]])
        self.assertEqual(native_rows._oracle(data), 10)
        self.assertEqual(native_rows._oracle(analysis(0, [], [[]])), 0)
        self.assertEqual(native_rows._oracle(analysis(11, [a], [[a]] * 12)), 2047)
        self.assertEqual(native_rows._evaluate(data), 10)
        self.native.assert_called_once_with(data, len(data))
        self.assertIn(b"\0", data)

    def test_malformed_payloads(self):
        a, b = key(1), key(2)
        valid = [incremental([a, b], [b]), analysis(1, [a], [[a], [b]])]
        invalid = [b"", b"\0", b"\0\1", b"\2\1\0", b"\0\0\0",
                   b"\0\x0d\0", b"\0\1\x0d", b"\1\1\1",
                   b"\1\0\0", b"\1\x0d\0",
                   incremental([a, a], []), incremental([a], [b, b]),
                   b"\1\1\0" + struct.pack("<I", 0xffffffff),
                   b"\0" * (native_rows._LIMIT + 1)]
        for data in valid:
            invalid.extend(data[:end] for end in range(len(data)))
            invalid.append(data + b"\0")
        for data in invalid:
            with self.subTest(length=len(data), prefix=data[:3]):
                self.assertEqual(native_rows._oracle(data), -1)
        for value in (None, True, bytearray(valid[0])):
            self.assertEqual(native_rows._oracle(value), -1)
        with self.assertRaises(ValueError):
            native_rows.decision([a, a], [])

    def test_large_valid_payload(self):
        data = analysis(0, [key(0)] * 32766, [[]])
        self.assertLessEqual(len(data), native_rows._LIMIT)
        self.assertEqual(native_rows._oracle(data), 0)

    def test_missing_invalid_and_failing_native(self):
        data = incremental([key(1)], [key(1)])
        for bindings in (None, {}, [], {"ccc_graph_rows": None}, {"ccc_graph_rows": 3}):
            with self.subTest(bindings=bindings):
                self.loader.return_value = bindings
                with self.assertLogs(native_rows.__name__, level="DEBUG"):
                    self.assertEqual(native_rows._evaluate(data), 1)
        self.loader.return_value = {"ccc_graph_rows": self.native}
        for result in (True, False, None, 1.0, -1, 0, 4097):
            self.native.side_effect = None
            self.native.return_value = result
            with self.subTest(result=result):
                with self.assertLogs(native_rows.__name__, level="DEBUG"):
                    self.assertEqual(native_rows._evaluate(data), 1)
        self.native.side_effect = RuntimeError("call failed")
        self.assertEqual(native_rows._evaluate(data), 1)
        self.loader.side_effect = RuntimeError("load failed")
        self.assertEqual(native_rows._evaluate(data), 1)
        with mock.patch.dict(sys.modules, {"native_metrics": None}):
            self.assertEqual(native_rows._evaluate(data), 1)

    def test_dependencies_and_oversized_fallbacks(self):
        a, b = key(1), key(2)
        rows = [{"keys": [a, a], "refs": [b, b]},
                {"keys": [b], "refs": [a]}, {"keys": [], "refs": []}]
        self.assertEqual(native_rows.dependencies(rows), [2, 1, 0])
        huge = [b] * (native_rows._LIMIT // 32)
        self.native.reset_mock()
        rows = [{"keys": [a], "refs": huge}, {"keys": [b], "refs": []}]
        self.assertEqual(native_rows.dependencies(rows), [2, 0])
        self.assertEqual(self.native.call_count, 1)
        self.native.reset_mock()
        rows = [{"keys": huge, "refs": [a]}, {"keys": [a], "refs": [b]}]
        self.assertEqual(native_rows.dependencies(rows), [2, 1])
        self.native.assert_not_called()
        self.assertIsNone(native_rows._pack_lists([huge], native_rows._LIMIT))
        with self.assertRaises(ValueError):
            native_rows.dependencies([])


class GraphCacheRowsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.cache = self.root / "cache"
        self.cache.mkdir(mode=0o700)
        self.names = ["a.py", "b.py"]
        for name in self.names:
            (self.root / name).write_text(name, encoding="utf-8")
        self.analyze = mock.Mock(side_effect=lambda name, source: (
            set(), {"b"} if name == "a.py" else set(), name == "b.py"))
        self.native = mock.Mock(side_effect=lambda data, size: native_rows._oracle(data))
        patches = [mock.patch.object(graph_cache, "_scope", side_effect=self.scope),
                   mock.patch.object(graph_cache, "_store", wraps=graph_cache._store),
                   mock.patch.dict(sys.modules, {"native_metrics": types.SimpleNamespace(
                       _load=lambda: {"ccc_graph_rows": self.native})})]
        self.scope_mock = patches[0].start()
        self.store = patches[1].start()
        patches[2].start()
        for patcher in patches:
            self.addCleanup(patcher.stop)

    def scope(self):
        return os.open(self.cache, graph_cache._DIRECTORY), key(7), "cache.json"

    def run_edges(self, names=None, root=None):
        names = self.names if names is None else names
        root = self.root if root is None else root
        hashes = {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in names}
        return graph_cache.edges(root, names, hashes, self.analyze)

    def test_warm_and_reordered_skip_writes(self):
        expected = {"a.py": ["b.py"], "b.py": []}
        self.assertEqual(self.run_edges(), (expected, ["b.py"], 0))
        self.assertEqual(self.run_edges(), (expected, ["b.py"], 2))
        graph, uncertain, hits = self.run_edges(self.names[::-1])
        self.assertEqual(graph, expected)
        self.assertEqual(list(graph), self.names[::-1])
        self.assertEqual((uncertain, hits), (["b.py"], 2))
        self.assertEqual(self.store.call_count, 1)
        self.assertEqual(self.analyze.call_count, 2)
        modes = [call.args[0][0] for call in self.native.call_args_list]
        self.assertIn(0, modes)
        self.assertIn(1, modes)

    def test_deletion_addition_content_corruption_and_root_write(self):
        self.run_edges()
        self.assertEqual(self.run_edges(["a.py"]), ({"a.py": []}, [], 1))
        self.assertEqual(self.store.call_count, 2)
        self.assertEqual(self.run_edges()[2], 1)
        self.assertEqual(self.store.call_count, 3)
        (self.root / "a.py").write_text("changed", encoding="utf-8")
        self.assertEqual(self.run_edges()[2], 1)
        self.assertEqual(self.store.call_count, 4)
        (self.cache / "cache.json").write_text("{}", encoding="utf-8")
        self.assertEqual(self.run_edges()[2], 0)
        self.assertEqual(self.store.call_count, 5)
        other = self.root / "other"
        other.mkdir()
        for name in self.names:
            (other / name).write_bytes((self.root / name).read_bytes())
        self.assertEqual(self.run_edges(root=other)[2], 0)
        self.assertEqual(self.store.call_count, 6)

    def test_native_error_preserves_graph_and_write_decisions(self):
        self.native.side_effect = RuntimeError("native unavailable")
        expected = {"a.py": ["b.py"], "b.py": []}
        self.assertEqual(self.run_edges(), (expected, ["b.py"], 0))
        self.assertEqual(self.run_edges(), (expected, ["b.py"], 2))
        self.assertEqual(self.store.call_count, 1)

    def test_unavailable_scope_keeps_source_authoritative(self):
        self.scope_mock.side_effect = None
        self.scope_mock.return_value = None
        self.assertEqual(self.run_edges()[2], 0)
        self.assertEqual(self.run_edges()[2], 0)
        self.store.assert_not_called()
        with mock.patch.object(graph_cache, "_source", side_effect=ValueError("changed")):
            with self.assertRaises(ValueError):
                self.run_edges()
