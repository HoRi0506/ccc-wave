"""Tests for the isolated CCC worker contract."""

import copy
import unittest

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"wave"))
from bench_contract import patch, select


class BenchContractTests(unittest.TestCase):
    def setUp(self):
        self.catalog = ["a.py", "b.py", "readme.md"]
        self.writable = ["a.py", "b.py"]

    def test_select_preserves_order_and_returns_fresh_list(self):
        reply = {"read": ["b.py", "a.py"]}
        before = copy.deepcopy((reply, self.catalog))
        result = select(reply, self.catalog)
        self.assertEqual(result, ["b.py", "a.py"])
        self.assertIsNot(result, reply["read"])
        self.assertIsNot(result, self.catalog)
        self.assertEqual((reply, self.catalog), before)
        result.append("readme.md")
        self.assertEqual((reply, self.catalog), before)

    def test_select_rejects_malformed_and_duplicate_requests(self):
        invalid = [
            None, True, 1, "read", [], ["a.py"], {},
            {"files": ["a.py"]},
            {"read": ["a.py"], "extra": None},
            {"read": None}, {"read": "a.py"}, {"read": {}},
            {"read": []}, {"read": ["missing.py"]},
            {"read": ["a.py", "a.py"]},
            {"read": ["a.py", None]}, {"read": [True]},
            {"read": [1]}, {"read": [["a.py"]]},
            {"read": [{"path": "a.py"}]},
        ]
        for reply in invalid:
            with self.subTest(reply=reply):
                before = copy.deepcopy((reply, self.catalog))
                with self.assertRaises(ValueError):
                    select(reply, self.catalog)
                self.assertEqual((reply, self.catalog), before)

    def test_patch_returns_fresh_dict_and_preserves_content(self):
        selected = select({"read": ["b.py", "a.py"]}, self.catalog)
        reply = {"files": {"a.py": "  hello\n", "b.py": "안녕\n"}}
        before = copy.deepcopy((reply, selected, self.writable))
        result = patch(reply, selected, self.writable)
        self.assertEqual(result, reply["files"])
        self.assertIsNot(result, reply["files"])
        self.assertEqual((reply, selected, self.writable), before)
        result["a.py"] = "changed"
        self.assertEqual((reply, selected, self.writable), before)

    def test_patch_accepts_a_subset_of_selected_files(self):
        selected = select({"read": self.catalog[:]}, self.catalog)
        self.assertEqual(
            patch({"files": {"b.py": "updated"}}, selected, self.writable),
            {"b.py": "updated"},
        )

    def test_patch_rejects_malformed_replies_and_contents(self):
        selected = select({"read": ["a.py"]}, self.catalog)
        invalid = [
            None, False, 1, "files", [], {},
            {"read": ["a.py"]},
            {"files": {"a.py": "ok"}, "extra": None},
            {"files": None}, {"files": []}, {"files": "text"},
            {"files": {}},
        ]
        invalid.extend(
            {"files": {"a.py": value}}
            for value in [
                None, True, 1, 1.5, [], {}, "", " \t\r\n",
                "\u2003", "\x00", "ok\x00text", "\ud800", "\udfff",
                "\ud800\udc00",
            ]
        )
        for reply in invalid:
            with self.subTest(reply=repr(reply)):
                before = copy.deepcopy((reply, selected, self.writable))
                with self.assertRaises(ValueError):
                    patch(reply, selected, self.writable)
                self.assertEqual((reply, selected, self.writable), before)

    def test_patch_requires_prior_selection_and_write_permission(self):
        cases = [
            (["a.py"], {"b.py": "unselected"}),
            (["readme.md"], {"readme.md": "readonly"}),
            (["a.py"], {"missing.py": "unknown"}),
            (["a.py"], {"a.py": "ok", "b.py": "unselected"}),
            (["a.py", "readme.md"], {"a.py": "ok", "readme.md": "readonly"}),
        ]
        for requested, files in cases:
            with self.subTest(requested=requested, files=files):
                selected = select({"read": requested}, self.catalog)
                reply = {"files": files}
                before = copy.deepcopy((reply, selected, self.writable))
                with self.assertRaises(ValueError):
                    patch(reply, selected, self.writable)
                self.assertEqual((reply, selected, self.writable), before)

    def test_patch_strict_utf8_byte_boundary(self):
        selected = select({"read": ["a.py"]}, self.catalog)
        boundary_values = [
            "a" * 81920,
            "é" * 40960,
            "€" * 27306 + "aa",
            "😀" * 20480,
        ]
        for value in boundary_values:
            with self.subTest(character=value[0]):
                self.assertEqual(len(value.encode("utf-8", errors="strict")), 81920)
                reply = {"files": {"a.py": value}}
                self.assertEqual(patch(reply, selected, self.writable), reply["files"])
                oversized = {"files": {"a.py": value + "a"}}
                with self.assertRaises(ValueError):
                    patch(oversized, selected, self.writable)
                self.assertEqual(oversized["files"]["a.py"], value + "a")

    def test_keys_are_used_without_normalization(self):
        catalog = ["./a.py", "a.py"]
        requested = {"read": ["./a.py"]}
        selected = select(requested, catalog)
        self.assertEqual(selected, ["./a.py"])
        self.assertEqual(
            patch({"files": {"./a.py": "ok"}}, selected, catalog),
            {"./a.py": "ok"},
        )
        with self.assertRaises(ValueError):
            patch({"files": {"a.py": "unselected"}}, selected, catalog)
        with self.assertRaises(ValueError):
            select({"read": ["a.py"]}, ["./a.py"])
        with self.assertRaises(ValueError):
            patch({"files": {"./a.py": "readonly"}}, selected, ["a.py"])
