"""Unit tests for requirements_map.required."""

import copy
import unittest

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"wave"))
from requirements_map import required


class RequiredTests(unittest.TestCase):
    LANGUAGE_TOOLS = {
        "python": ["pyright", "python3"],
        "c": ["clang", "clangd"],
        "cpp": ["clang", "clangd"],
        "java": ["jdk", "jdtls"],
        "javascript": ["node", "typescript-language-server"],
        "typescript": ["node", "typescript-language-server"],
        "go": ["go", "gopls"],
        "rust": ["cargo", "clippy", "rust-analyzer"],
    }
    MANIFEST_TOOLS = {
        "pyproject.toml": ["pyright", "python3"],
        "setup.py": ["pyright", "python3"],
        "requirements.txt": ["pyright", "python3"],
        "pytest.ini": ["pyright", "pytest", "python3"],
        "CMakeLists.txt": ["clang", "clangd", "cmake"],
        "pom.xml": ["jdk", "jdtls", "maven"],
        "build.gradle": ["gradle", "jdk", "jdtls"],
        "build.gradle.kts": ["gradle", "jdk", "jdtls"],
        "package.json": ["node", "typescript-language-server"],
        "tsconfig.json": ["node", "typescript-language-server"],
        "go.mod": ["go", "gopls"],
        "Cargo.toml": ["cargo", "clippy", "rust-analyzer"],
    }

    def test_empty_and_missing_keys(self):
        for scan in ({}, {"languages": {}}, {"build_files": []},
                     {"languages": {}, "build_files": []}):
            with self.subTest(scan=scan):
                self.assertEqual(required(scan), [])

    def test_every_language_key_with_arbitrary_metadata(self):
        for language, expected in self.LANGUAGE_TOOLS.items():
            for metadata in (None, False, 0, "anything", [], {"nested": [1]}):
                with self.subTest(language=language, metadata=metadata):
                    self.assertEqual(
                        required({"languages": {language: metadata}}), expected
                    )

    def test_every_manifest(self):
        for manifest, expected in self.MANIFEST_TOOLS.items():
            with self.subTest(manifest=manifest):
                self.assertEqual(required({"build_files": [manifest]}), expected)

    def test_manifest_paths_use_posix_basename(self):
        for manifest, expected in self.MANIFEST_TOOLS.items():
            for prefix in ("nested/project/", "./", "../", "/", "a//b/",
                           "windows\\directory/"):
                with self.subTest(manifest=manifest, prefix=prefix):
                    self.assertEqual(
                        required({"build_files": [prefix + manifest]}), expected
                    )
            for path in (manifest + "/", "nested/" + manifest + "/",
                         "windows\\" + manifest):
                with self.subTest(ignored_path=path):
                    self.assertEqual(required({"build_files": [path]}), [])
        self.assertEqual(
            required({"build_files": ["", "/", "nested/", ".", ".."]}), []
        )

    def test_exact_case_and_unknown_inputs(self):
        scan = {
            "languages": {
                "Python": None, "C": None, "CPP": None, "Java": None,
                "JavaScript": None, "TypeScript": None, "Go": None,
                "Rust": None, "ruby": {"python": True},
                "unknown": "javascript", " python": None, "python ": None,
            },
            "build_files": [
                "PYPROJECT.TOML", "Setup.py", "Requirements.txt", "Pytest.ini",
                "cmakelists.txt", "Pom.xml", "Build.gradle", "Build.gradle.kts",
                "Package.json", "Tsconfig.json", "Go.mod", "cargo.toml",
                "Gemfile", "main.py", "package.json.bak", " package.json",
            ],
        }
        self.assertEqual(required(scan, pytest=True), [])

    def test_mixed_sources_and_duplicates_form_sorted_union(self):
        scan = {
            "languages": dict.fromkeys(self.LANGUAGE_TOOLS),
            "build_files": (
                list(self.MANIFEST_TOOLS)
                + ["nested/" + name for name in self.MANIFEST_TOOLS]
                + ["package.json", "pom.xml", "unrelated.txt"]
            ),
        }
        expected = [
            "cargo", "clang", "clangd", "clippy", "cmake", "go", "gopls",
            "gradle", "jdk", "jdtls", "maven", "node", "pyright", "pytest",
            "python3", "rust-analyzer", "typescript-language-server",
        ]
        result = required(scan)
        self.assertIsInstance(result, list)
        self.assertTrue(all(isinstance(tool, str) for tool in result))
        self.assertEqual(result, expected)
        self.assertEqual(result, sorted(set(result)))

    def test_language_and_manifest_conditions_are_additive(self):
        self.assertEqual(
            required({"languages": {"python": None},
                      "build_files": ["pom.xml", "build.gradle.kts"]}),
            ["gradle", "jdk", "jdtls", "maven", "pyright", "python3"],
        )
        self.assertEqual(
            required({"languages": {"c": None, "cpp": None},
                      "build_files": ["CMakeLists.txt"]}),
            ["clang", "clangd", "cmake"],
        )

    def test_pytest_flag_requires_python_inference(self):
        python_sources = [{"languages": {"python": None}}] + [
            {"build_files": [name]}
            for name in ("pyproject.toml", "setup.py", "requirements.txt")
        ]
        for scan in python_sources:
            for flag in (False, None, 0, "", True, 1, "enabled"):
                with self.subTest(scan=scan, flag=flag):
                    expected = ["pyright", "python3"]
                    if flag:
                        expected = ["pyright", "pytest", "python3"]
                    self.assertEqual(required(scan, pytest=flag), expected)
        self.assertEqual(required({}, pytest=True), [])
        self.assertEqual(
            required({"languages": {"java": None}}, pytest=True),
            ["jdk", "jdtls"],
        )

    def test_pytest_ini_enables_pytest_without_flag(self):
        scan = {"build_files": ["config/pytest.ini"]}
        self.assertEqual(required(scan), ["pyright", "pytest", "python3"])
        for flag in (False, None, 0, True):
            with self.subTest(flag=flag):
                self.assertEqual(
                    required(scan, pytest=flag), ["pyright", "pytest", "python3"]
                )

    def test_inputs_are_unchanged_and_results_are_independent(self):
        scan = {
            "languages": {"python": {"files": ["main.py"]}, "rust": []},
            "build_files": ["nested/package.json", "pytest.ini", "pytest.ini"],
            "extra": {"values": [1, 2]},
        }
        before = copy.deepcopy(scan)
        for flag in (False, True):
            with self.subTest(flag=flag):
                result = required(scan, pytest=flag)
                self.assertEqual(scan, before)
                expected = list(result)
                result.append("sentinel")
                self.assertEqual(required(scan, pytest=flag), expected)
                self.assertEqual(scan, before)


if __name__ == "__main__":
    unittest.main()
