"""Public check CLI plus native fixtures for installed toolchains."""
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "wave/checks.py"


sys.path.insert(0, str(SCRIPT.parent))
SPEC = importlib.util.spec_from_file_location("checks", SCRIPT)
checks = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(checks)


class CheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "source"
        self.root.mkdir()

    def write(self, name, content):
        p = self.root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)

    def check(self, expected, *files):
        result = subprocess.run([sys.executable, "-B", SCRIPT, self.root, *files],
                                text=True, capture_output=True)
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        body = json.loads(result.stdout)
        self.assertEqual(body["state"], ["verified", "sinking", "anchor"][expected])
        return body["checks"]

    def test_unsafe_inputs_rejected(self):
        self.write("source.py", "")
        self.write("build/generated.py", "")
        self.write("keys/credentials.py", "")
        self.write("secret.py", "")
        self.write(".hidden/file.py", "")
        (self.root / "alias.py").symlink_to("source.py")
        (self.root / "link").symlink_to("keys")
        self.write("keys/other.py", "")
        for path in ("../source.py", "build/generated.py", ".hidden/file.py",
                     "keys/credentials.py", "alias.py", self.root / "source.py",
                     "keys/../source.py", "link/other.py", "secret.py", "x.txt"):
            with self.subTest(path=path):
                self.assertEqual(self.check(2, path), [])

    def test_python_isolated(self):
        for name in ("target/marker", ".env", "client.key", "secrets.json",
                     ".git/config", "node_modules/lib/code", "private.pem"):
            self.write(name, "secret")
        self.write("answer.py", "def answer(): return 42")
        self.write("tests/test_answer.py", """
from pathlib import Path
import unittest
from answer import answer

class Test(unittest.TestCase):
    def test_answer(self):
        self.assertEqual(answer(), 42)
        self.assertFalse(any(Path(p).exists() for p in (
            'target', '.env', 'client.key', 'secrets.json', '.git', 'node_modules', 'private.pem')))
        Path('created').touch()
""")
        result = self.check(0, "answer.py", "tests/test_answer.py")
        self.assertEqual(result[-1]["tests_passed"], 1)
        self.assertFalse((self.root / "created").exists())
        self.assertFalse((self.root / "__pycache__").exists())
        self.write("answer.py", "def answer(): return 7")
        self.check(1, "answer.py")

    def test_overrides(self):
        self.write("answer.py", "value = 1")
        self.write("test_answer.py", """
import unittest
from answer import value
class Test(unittest.TestCase):
    def test_value(self):
        self.assertEqual(value, 2)
""")
        def run(changes):
            return checks.run(self.root, ["answer.py"], changes)["state"]

        self.assertEqual(run({"answer.py": "value = 2"}), "verified")
        self.assertEqual(run({"answer.py": "value = 3"}), "sinking")
        self.assertEqual(run({"test_answer.py": ""}), "anchor")
        self.assertEqual(run({"../answer.py": ""}), "anchor")
        self.assertEqual(run({"answer.py": 123}), "anchor")
        self.assertEqual((self.root / "answer.py").read_text(), "value = 1")

    def test_unavailable_tools(self):
        self.write("Example.java", "class Example {}")
        self.write("go.mod", "module example\n")
        self.write("a.go", "package example")
        self.write("example.ts", "const a: number = 42;")
        for file in ("Example.java", "a.go", "example.ts"):
            with self.subTest(file=file):
                result = subprocess.run([sys.executable, "-B", SCRIPT, self.root, file],
                                        env={"PATH": ""}, text=True, capture_output=True)
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertEqual(json.loads(result.stdout)["checks"][0]["detail"], "tool missing")

    def test_other_detectors(self):
        self.write("test_math.py", "def test_sum(): assert 1 + 1 == 2")
        self.assertTrue(checks.use_pytest(self.root))
        self.write("target/surefire-reports/TEST-sample.xml",
                   "<testsuite><testcase/><testcase><skipped/></testcase></testsuite>")
        self.assertEqual(checks.passed("xml", "", self.root), 1)
        output = '{"Action":"pass","Test":"Example"}\n{"Action":"pass"}'
        self.assertEqual(checks.passed("go", output, self.root), 1)
        self.assertEqual(checks.passed("ctest", "1/1 Test #1: x ... ***Skipped", self.root), 0)

    def test_no_tests(self):
        self.write("answer.py", "x = 5")
        self.check(2, "answer.py")
        self.write("test_empty.py", """
import unittest
class Test(unittest.TestCase):
    @unittest.skip('not ready')
    def test_x(self): pass
""")
        self.check(2, "answer.py")
        self.write("answer.py", "bad syntax")
        self.check(1, "answer.py")

    @unittest.skipUnless(shutil.which("cc") and shutil.which("c++"), "compiler unavailable")
    def test_static_native(self):
        self.write("a.c", "int a(void) { return 1; }")
        self.write("b.cpp", "int b() { return 2; }")
        result = self.check(2, "a.c", "b.cpp")
        self.assertEqual([c["exit_code"] for c in result], [0, 0, None])
        self.write("b.cpp", "int b() { } x")
        self.check(1, "a.c", "b.cpp")

    @unittest.skipUnless(shutil.which("cmake") and shutil.which("ctest"), "CMake unavailable")
    def test_cmake(self):
        self.write("a.c", "int main(void) {return 0;}")
        self.write("CMakeLists.txt", """
cmake_minimum_required(VERSION 3.16)
project(example C)
enable_testing()
add_executable(main a.c)
add_test(NAME main COMMAND main)
""")
        result = self.check(0, "a.c")
        self.assertEqual(result[-1]["tests_passed"], 1)
        self.assertFalse((self.root / "build").exists())

    @unittest.skipUnless(shutil.which("node"), "Node unavailable")
    def test_node(self):
        self.write("sample.test.js", "require('node:test')('sum', () => 1 + 1)")
        self.check(0, "sample.test.js")
        self.write("sample.test.js", "require('node:test')('sum', () => {throw Error()})")
        self.check(1, "sample.test.js")

    @unittest.skipUnless(shutil.which("cargo"), "Cargo unavailable")
    def test_rust(self):
        self.write("Cargo.toml", '[package]\nname="sample"\nversion="0.1.0"\nedition="2021"\n')
        self.write("Cargo.lock", 'version = 3\n[[package]]\nname = "sample"\nversion = "0.1.0"\n')
        self.write("src/lib.rs", "#[test] fn sum() { assert_eq!(2+2,4); }")
        self.check(0, "src/lib.rs")
        self.assertFalse((self.root / "target").exists())


if __name__ == "__main__":
    unittest.main()
