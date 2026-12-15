"""Independent tests for offline worker selection."""

import unittest

from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"wave"))
from assignment_rules import rank


class RankTests(unittest.TestCase):
    EXPECTED = {
        "implement": (
            ("codex-worker", "codex", "claude-odyssey"),
            ("claude-worker", "claude", "codex-verifier"),
        ),
        "repair": (
            ("codex-worker", "codex", "claude-odyssey"),
            ("claude-worker", "claude", "codex-verifier"),
        ),
        "tests": (
            ("test-writer", "codex", "claude-odyssey"),
            ("test-writer", "claude", "codex-verifier"),
        ),
    }

    def test_default_order_for_every_kind_and_size(self):
        for kind, (codex, claude) in self.EXPECTED.items():
            for size, expected in (
                ("small", [claude, codex]),
                ("large", [codex, claude]),
            ):
                with self.subTest(kind=kind, size=size):
                    self.assertEqual(rank(kind, size), expected)
                    self.assertEqual(rank(kind, size, preferred=None), expected)

    def test_preference_overrides_only_order(self):
        for kind, (codex, claude) in self.EXPECTED.items():
            for size in ("small", "large"):
                for preferred, expected in (
                    ("codex", [codex, claude]),
                    ("claude", [claude, codex]),
                ):
                    with self.subTest(kind=kind, size=size, preferred=preferred):
                        self.assertEqual(
                            rank(kind, size, preferred=preferred), expected
                        )

    def test_invalid_arguments_raise_value_error(self):
        invalid_types = (False, True, 0, 1, 1.5, [], {}, ["codex"], {"x": 1})
        invalid_values = {
            "kind": invalid_types + (None, "", "Implement", "implement ", "test", "codex", b"implement"),
            "size": invalid_types + (None, "", "Small", "small ", "medium", "codex", b"small"),
            "preferred": invalid_types + ("", "Codex", "claude ", "small", "other", b"codex"),
        }
        for argument, values in invalid_values.items():
            for value in values:
                arguments = {"kind": "implement", "size": "small", "preferred": None}
                arguments[argument] = value
                with self.subTest(argument=argument, value=value):
                    with self.assertRaises(ValueError):
                        rank(**arguments)

    def test_each_call_returns_a_fresh_list(self):
        codex, claude = self.EXPECTED["tests"]
        expected = [claude, codex]
        first = rank("tests", "small")
        second = rank("tests", "small")
        self.assertIsInstance(first, list)
        self.assertIsInstance(second, list)
        self.assertIsNot(first, second)
        self.assertEqual(first, expected)
        self.assertEqual(second, expected)
        first.clear()
        self.assertEqual(second, expected)
        self.assertEqual(rank("tests", "small"), expected)
