"""Navigation safety, mixed workspace and optional real clangd checks."""
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "wave"))
import language
import lsp_client


class Navigation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / "project space"
        self.root.mkdir()

    def file(self, rel, content="sample = 1"):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        return path

    def test_mixed(self):
        for ext in ("py", "c", "cpp", "java", "tsx", "js", "rs", "go"):
            self.file("src/source." + ext)
        for folder in ("build", ".venv", "vendor", "target", "node_modules", "dist"):
            self.file(folder + "/source.py")
        self.file("backend/pom.xml")
        self.file("CMakeLists.txt")
        (self.root/"escape").symlink_to(self.base)
        scan = language.scan(self.root)
        self.assertEqual(set(scan["languages"]), set(language.PROFILES))
        self.assertEqual(scan["languages"]["python"]["files"], 1)
        self.assertEqual(scan["build_files"], ["CMakeLists.txt", "backend/pom.xml"])

    def test_project_command_ignored(self):
        server = self.file("local/pyright-langserver", "#!/bin/sh\nexit 33\n")
        server.chmod(0o700)
        (self.base / server.name).symlink_to(server)
        self.file("source.py")
        with patch.dict(os.environ, PATH=f".:{self.base}:{server.parent}"):
            data = language.query(self.root, "source.py", "definition", 1, 1)
        self.assertEqual(data["engine"], "text")
        self.assertEqual(data["reason"], "server_unavailable")
        self.assertEqual(data["result"], [{"path": "source.py", "line": 1}])

    def test_bad_location(self):
        external = self.base / "outside.py"
        external.write_text("sample")
        self.file("generated/out.py")
        (self.root / "file.py").symlink_to(external)
        for rel in ("generated/out.py", "../outside.py", str(external), "file.py"):
            with self.assertRaises(ValueError):
                language.query(self.root, rel, "definition", 1, 1)
        filtered = lsp_client.restrict([{"uri": external.as_uri()},
                                        {"location": {"uri": external.as_uri()}}], self.root)
        self.assertEqual(filtered, [])

    def test_utf16(self):
        self.assertEqual(language.position("💿word", 1, 3), ("💿word", 1))
        for x, y in ((1, 2), (1, 8), (0, 1), (1, 0)):
            with self.assertRaises(ValueError):
                language.position("💿word", x, y)

    def test_no_semantic_result(self):
        self.file("a file.py", "thing = 1")
        self.file("b.py", "print(thing)\notherthing = 2")
        self.file("target/out.py", "thing")
        with patch.object(lsp_client, "query", return_value=[]):
            data = language.query(self.root, "a file.py", "references", 1, 2)
        self.assertIn(data["engine"], ("rg", "text"))
        self.assertEqual(data["result"], [{"path": "a file.py", "line": 1},
                                          {"path": "b.py", "line": 1}])

    @unittest.skipUnless(shutil.which("clangd"), "optional system clangd unavailable")
    def test_clangd(self):
        src = "int add(int n) {return n + 1;}\nint main(void) {return add(1);}\n"
        for ext in ("c", "cpp"):
            path = self.file("sample." + ext, src)
            for operation in ("definition", "references", "hover", "symbols"):
                with self.subTest(file=path.name, operation=operation):
                    data = language.query(self.root, path.name, operation, 2, 25)
                    self.assertEqual(data["engine"], "lsp", data)
                    self.assertTrue(data["result"])
                    if operation == "definition":
                        match = data["result"][0]
                        self.assertEqual(match["uri"], path.name)
                        self.assertEqual(match["range"]["start"]["line"], 0)


if __name__ == "__main__":
    unittest.main()
