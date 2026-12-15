import os
import tempfile
import unittest
from pathlib import Path

import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'wave'))
from scope_paths import selected_paths


class Selection(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name).resolve()
        for rel in ("a/b/c", "ab", "공백 폴더", "유니코드ü/하위", "x"):
            (self.root / rel).mkdir(parents=True)
        (self.root / "f.txt").write_text("data")
        os.symlink(str(self.root / "a"), str(self.root / "link"))
        os.symlink(str(self.root / "ab"), str(self.root / "a" / "inner"))
        os.symlink(str(self.root / "x"), str(self.root / "ab" / "xl"))

    def tearDown(self):
        self._tmp.cleanup()

    def bad(self, names):
        with self.assertRaises(ValueError) as ctx:
            selected_paths(self.root, names)
        return str(ctx.exception)

    def test_success_sorted(self):
        names = ["공백 폴더", "ab", "a/b", "유니코드ü/하위"]
        self.assertEqual(selected_paths(self.root, names),
                         sorted(names))

    def test_returns_str_list(self):
        out = selected_paths(self.root, ["a/b/c"])
        self.assertEqual(out, ["a/b/c"])
        self.assertIsInstance(out[0], str)

    def test_sibling_prefix_allowed(self):
        self.assertEqual(selected_paths(self.root, ["ab", "a"]), ["a", "ab"])

    def test_invalid_syntax(self):
        for name in ("", "/abs", str(self.root / "a"), "a//b", "a/", "/",
                     ".", "..", "./a", "a/.", "a/../ab", "a/b/..",
                     "a\x00b"):
            with self.subTest(name=name):
                self.bad([name])

    def test_invalid_types(self):
        for names in (("a",), "a", None, {"a"}, [1], [b"a"], [None]):
            with self.subTest(names=names):
                self.bad(names)
        with self.assertRaises(ValueError):
            selected_paths(str(self.root), ["a"])
        with self.assertRaises(ValueError):
            selected_paths(Path("relative"), ["a"])

    def test_symlinks_any_level(self):
        for name in ("link", "link/b", "a/inner", "a/inner/xl", "ab/xl"):
            with self.subTest(name=name):
                self.bad([name])

    def test_file_and_missing(self):
        for name in ("f.txt", "f.txt/sub", "missing", "a/missing", "ab/b"):
            with self.subTest(name=name):
                self.bad([name])

    def test_duplicates(self):
        self.bad(["a", "a"])
        self.bad(["a/b", "ab", "a/b"])

    def test_nested_both_directions(self):
        self.bad(["a", "a/b"])
        self.bad(["a/b", "a"])
        self.bad(["a/b/c", "a"])
        self.bad(["a", "a/b/c"])

    def test_alias_same_directory(self):
        # Case-insensitive FS: alias of same inode; case-sensitive: missing.
        self.bad(["a", "A"])
        self.bad(["A/b", "a"])

    def test_size_boundaries(self):
        names = ["d%02d" % i for i in range(33)]
        for name in names:
            (self.root / name).mkdir()
        self.assertEqual(selected_paths(self.root, names[:32]),
                         sorted(names[:32]))
        self.bad(names)
        self.bad([])
        self.assertEqual(selected_paths(self.root, ["x"]), ["x"])

    def test_input_not_mutated(self):
        names = ["ab", "a/b"]
        snapshot = list(names)
        out = selected_paths(self.root, names)
        self.assertEqual(names, snapshot)
        self.assertIsNot(out, names)
        bad = ["a", "a"]
        self.bad(bad)
        self.assertEqual(bad, ["a", "a"])

    def test_generic_message(self):
        name = "secret-name-공백"
        message = self.bad([name])
        self.assertNotIn(name, message)
        self.assertNotIn(str(self.root), message)
        message = self.bad(["f.txt"])
        self.assertNotIn("f.txt", message)

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0,
                     "root bypasses permissions")
    def test_io_failure_is_value_error(self):
        locked = self.root / "locked"
        (locked / "inner").mkdir(parents=True)
        os.chmod(str(locked), 0)
        try:
            with self.assertRaises(ValueError) as ctx:
                selected_paths(self.root, ["locked/inner"])
            self.assertIsNone(ctx.exception.__cause__)
            self.assertTrue(ctx.exception.__suppress_context__)
        finally:
            os.chmod(str(locked), 0o700)


if __name__ == "__main__":
    unittest.main()
