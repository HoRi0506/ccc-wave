"""Behavioral coverage for flattened planning modules; execution is deferred to the host."""
import hashlib
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import graph_cache
import repo_map
import session_scope


class GraphCacheTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "project"
        self.root.mkdir()
        self.directory = Path(temporary.name) / "ccc"
        self.directory.mkdir(mode=0o700)
        self.token = "a" * 64
        self.names = ["owner.py", "use.py", "call.py"]
        self.analyze = mock.Mock(wraps=repo_map.analyze)
        self.location = mock.Mock(return_value=self.directory / "scope")
        for patch in (mock.patch.object(session_scope, "session", side_effect=lambda: self.token), mock.patch.object(session_scope, "location", self.location)):
            patch.start()
            self.addCleanup(patch.stop)
        self.write("owner.py", "class Owned:\n    pass\n")
        self.write("use.py", "import owner\nowner.Owned()\n")
        self.write("call.py", "Owned()\n")

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    @property
    def cache(self):
        return self.directory / ("graph-cache-v1-" + self.token + ".json")

    def invoke(self, names=None, root=None, analyze=None):
        names = self.names if names is None else names
        root = self.root if root is None else root
        hashes = {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in names}
        return graph_cache.edges(root, names, hashes, self.analyze if analyze is None else analyze)

    def sealed(self, payload):
        body = {key: value for key, value in payload.items() if key != "checksum"}
        payload = dict(body, checksum=hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode("ascii")).hexdigest())
        return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")

    def test_cold_warm_and_private_payload(self):
        graph, uncertain, hits = self.invoke()
        self.assertEqual(graph, {"owner.py": [], "use.py": ["owner.py"], "call.py": []})
        expected = [name for name in self.names if repo_map.analyze(name, (self.root / name).read_bytes().decode("utf-8-sig"))[2]]
        self.assertEqual(uncertain, expected)
        self.assertEqual(hits, 0)
        self.assertEqual(self.analyze.call_count, 3)
        self.assertEqual(self.invoke(), (graph, uncertain, 3))
        self.assertEqual(self.analyze.call_count, 3)
        self.location.assert_called_with(create=True)
        self.assertEqual(stat.S_IMODE(self.cache.stat().st_mode), 0o600)
        for value in (str(self.root), "Owned", "owner.py", "use.py", "import owner"):
            self.assertNotIn(value, self.cache.read_text(encoding="utf-8"))

    def test_edit_rename_delete_and_stale_rows(self):
        self.invoke()
        self.write("owner.py", "class Renamed:\n    pass\n")
        graph, _, hits = self.invoke()
        self.assertEqual(graph["use.py"], ["owner.py"])
        self.assertEqual(hits, 2)
        self.write("use.py", "import absent\n")
        self.assertEqual(self.invoke()[0]["use.py"], [])
        (self.root / "owner.py").rename(self.root / "renamed.py")
        names = ["call.py", "renamed.py", "use.py"]
        self.assertEqual(self.invoke(names)[2], 2)
        (self.root / "call.py").unlink()
        names = ["use.py", "renamed.py"]
        self.write("use.py", "import renamed\n")
        graph, _, hits = self.invoke(names)
        self.assertEqual(graph, {"use.py": ["renamed.py"], "renamed.py": []})
        self.assertEqual(hits, 1)
        self.assertEqual(len(json.loads(self.cache.read_bytes())["rows"]), 2)

    def test_root_and_session_separation(self):
        self.invoke()
        other = self.root.with_name("other")
        other.mkdir()
        for name in self.names:
            (other / name).write_bytes((self.root / name).read_bytes())
        self.assertEqual(self.invoke(root=other)[2], 0)
        self.assertEqual(self.invoke()[2], 0)
        self.token = "b" * 64
        self.assertEqual(self.invoke()[2], 0)
        self.assertEqual(self.invoke()[2], 3)
        self.token = "a" * 64
        self.assertEqual(self.invoke()[2], 3)

    def test_no_session_and_scope_failure(self):
        self.token = None
        self.assertEqual(self.invoke()[2], 0)
        self.assertEqual(self.invoke()[2], 0)
        self.location.assert_not_called()
        self.token = "a" * 64
        self.location.side_effect = OSError("unavailable")
        self.assertEqual(self.invoke()[2], 0)
        self.assertEqual(list(self.directory.iterdir()), [])

    def test_corrupt_cache_is_only_a_miss(self):
        self.invoke()
        raw = self.cache.read_bytes()
        valid = json.loads(raw)
        bad = json.loads(raw)
        next(iter(bad["rows"].values()))["unknown"] = 1
        cases = [b"{", b"\xff", b" " * (512 * 1024 + 1), self.sealed(bad), raw.replace(b'"schema":1', b'"schema":1,"schema":1')]
        cases.append(json.dumps(dict(valid, checksum="0" * 64)).encode())
        for field, value in (("schema", True), ("root", "0" * 64), ("session", "b" * 64), ("rows", [])):
            cases.append(self.sealed(dict(valid, **{field: value})))
        row = {"keys": ["bad"], "refs": [], "unknown": False}
        cases.append(self.sealed(dict(valid, rows={"f" * 64: row})))
        for data in cases:
            with self.subTest(size=len(data), prefix=data[:30]):
                self.cache.write_bytes(data)
                graph, _, hits = self.invoke()
                self.assertEqual(hits, 0)
                self.assertEqual(graph["use.py"], ["owner.py"])

    def test_unsafe_cache_metadata_is_not_repaired(self):
        self.invoke()
        self.cache.unlink()
        outside = self.directory / "sentinel"
        outside.write_bytes(b"unchanged")
        self.cache.symlink_to(outside)
        self.assertEqual(self.invoke()[2], 0)
        self.assertTrue(self.cache.is_symlink())
        self.assertEqual(outside.read_bytes(), b"unchanged")
        self.cache.unlink()
        self.cache.write_text("{}", encoding="utf-8")
        self.cache.chmod(0o644)
        self.assertEqual(self.invoke()[2], 0)
        self.assertEqual(self.cache.read_text(encoding="utf-8"), "{}")
        self.cache.chmod(0o600)
        self.cache.unlink()
        self.cache.mkdir()
        self.assertEqual(self.invoke()[2], 0)
        self.cache.rmdir()
        self.directory.chmod(0o777)
        try:
            self.assertEqual(self.invoke()[2], 0)
        finally:
            self.directory.chmod(0o700)
        with mock.patch.object(os, "geteuid", return_value=os.geteuid() + 1):
            self.assertEqual(self.invoke()[2], 0)
        trusted = self.directory.with_name("trusted")
        self.directory.rename(trusted)
        self.directory.symlink_to(trusted, target_is_directory=True)
        self.assertEqual(self.invoke()[2], 0)

    def test_nonregular_files_close_descriptors(self):
        os.mkfifo(self.cache, 0o600)
        native_open, native_close = os.open, os.close
        opened, closed = [], []
        def opening(*args, **kwargs):
            fd = native_open(*args, **kwargs)
            opened.append(fd)
            return fd
        def closing(fd):
            closed.append(fd)
            native_close(fd)
        with mock.patch.object(os, "open", side_effect=opening), mock.patch.object(os, "close", side_effect=closing):
            self.assertEqual(self.invoke()[2], 0)
            self.assertTrue(stat.S_ISFIFO(self.cache.lstat().st_mode))
            self.token = None
            path = self.root / "bad.py"
            for is_directory in (False, True):
                path.mkdir() if is_directory else os.mkfifo(path, 0o600)
                with self.assertRaises(ValueError):
                    graph_cache.edges(self.root, ["bad.py"], {"bad.py": "0" * 64}, self.analyze)
                path.rmdir() if is_directory else path.unlink()
            path.symlink_to(self.root / "owner.py")
            with self.assertRaises(OSError):
                graph_cache.edges(self.root, ["bad.py"], {"bad.py": "0" * 64}, self.analyze)
            path.unlink()
            (self.root / "link").symlink_to(self.root, target_is_directory=True)
            with self.assertRaises(OSError):
                graph_cache.edges(self.root, ["link/owner.py"], {"link/owner.py": "0" * 64}, self.analyze)
        self.assertCountEqual(opened, closed)

    def test_source_bytes_bom_bounds_and_snapshot(self):
        self.token = None
        analyze = mock.Mock(return_value=([], set(), False))
        self.write("one.py", "\ufeff# π\n")
        self.invoke(["one.py"], analyze=analyze)
        analyze.assert_called_once_with("one.py", "# π\n")
        path = self.root / "one.py"
        path.write_bytes(b"#" + b"x" * 81919)
        self.invoke(["one.py"], analyze=analyze)
        for data in (b"#" + b"x" * 81920, b"\xff"):
            path.write_bytes(data)
            with self.assertRaises(ValueError):
                self.invoke(["one.py"], analyze=analyze)
        path.write_bytes(b"#new\n")
        with self.assertRaises(ValueError):
            graph_cache.edges(self.root, ["one.py"], {"one.py": "0" * 64}, analyze)

    def test_all_owner_keys_order_and_uncertainty(self):
        names = ["pkg/__init__.py", "pkg/mod.py", "other/mod.py", "owner.cpp", "use.cpp"] + [f"f{i}.py" for i in range(7)]
        for name in names:
            self.write(name, "# empty\n")
        def analyze(name, text):
            return (["Owned"] if name == "owner.cpp" else [], {"pkg", "pkg.mod", "mod.py", "Owned", "use"} if name == "use.cpp" else set(), name.endswith("mod.py"))
        graph, uncertain, hits = self.invoke(names, analyze=analyze)
        expected = names[:4]
        self.assertEqual(graph["use.cpp"], expected)
        self.assertEqual(uncertain, [names[1], names[2]])
        self.assertEqual(hits, 0)
        graph, uncertain, hits = self.invoke(list(reversed(names)), analyze=mock.Mock(side_effect=AssertionError("warm analysis")))
        self.assertEqual(graph["use.cpp"], list(reversed(expected)))
        self.assertEqual(uncertain, [names[2], names[1]])
        self.assertEqual(hits, 12)

    def test_write_failure_and_oversized_output_are_optional(self):
        with mock.patch.object(os, "replace", side_effect=OSError("unavailable")):
            self.assertEqual(self.invoke()[2], 0)
        self.assertEqual(list(self.directory.iterdir()), [])
        huge = mock.Mock(return_value=([], {str(index) for index in range(8200)}, False))
        self.assertEqual(self.invoke(["owner.py"], analyze=huge)[2], 0)
        self.assertEqual(list(self.directory.iterdir()), [])

    def test_analysis_error_propagates(self):
        self.analyze.side_effect = RuntimeError("analysis failed")
        with self.assertRaisesRegex(RuntimeError, "analysis failed"):
            self.invoke()
        self.assertEqual(list(self.directory.iterdir()), [])

    def test_concurrent_snapshots_remain_complete(self):
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: self.invoke(), range(8)))
        self.assertTrue(all(result[0] == results[0][0] for result in results))
        self.assertEqual(self.invoke()[2], 3)
        self.assertEqual([path.name for path in self.directory.iterdir()], [self.cache.name])


if __name__ == "__main__":
    unittest.main()
