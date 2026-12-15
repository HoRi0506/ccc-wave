"""Check public summaries and validation using the standard library."""

import copy
import unittest

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'wave'))
from session_listing import summarize


A = "0123456789abcdef"
B = "fedcba9876543210"
C = "0000000000000000"


class SummarizeTests(unittest.TestCase):
    def assert_invalid(self, snapshot, current=A):
        with self.assertRaises(ValueError) as caught:
            summarize(snapshot, current)
        self.assertEqual(str(caught.exception), "invalid input")

    def test_membership_and_exact_output(self):
        snapshot = {"sessions": [A], "disconnected": [B]}
        for current, membership in ((A, "connected"), (B, "disconnected"),
                                    (C, "unknown")):
            with self.subTest(current=current):
                self.assertEqual(summarize(snapshot, current), {
                    "connected": 1, "disconnected": 1, "current": membership,
                })

    def test_empty(self):
        self.assertEqual(summarize({"sessions": [], "disconnected": []}, A), {
            "connected": 0, "disconnected": 0, "current": "unknown",
        })

    def test_maximum_sizes(self):
        aliases = [format(i, "016x") for i in range(64)]
        snapshot = {"sessions": aliases[:32], "disconnected": aliases[32:]}
        self.assertEqual(summarize(snapshot, aliases[-1]), {
            "connected": 32, "disconnected": 32, "current": "disconnected",
        })

    def test_extra_keys_ignored_and_input_unchanged(self):
        snapshot = {"sessions": [A], "disconnected": [],
                    "current": B, "extra": {"secret": [None, 17]}}
        original = copy.deepcopy(snapshot)
        self.assertEqual(summarize(snapshot, A), {
            "connected": 1, "disconnected": 0, "current": "connected",
        })
        self.assertEqual(snapshot, original)

    def test_invalid_snapshot_and_missing_keys(self):
        for snapshot in (None, [], "data", 1, True, {},
                         {"sessions": []}, {"disconnected": []}):
            with self.subTest(snapshot=snapshot):
                self.assert_invalid(snapshot)

    def test_invalid_lists(self):
        invalid = (None, (), {}, "", 1, True, [A, A],
                   [format(i, "016x") for i in range(33)])
        for key in ("sessions", "disconnected"):
            for value in invalid:
                with self.subTest(key=key, value=value):
                    snapshot = {"sessions": [], "disconnected": []}
                    snapshot[key] = value
                    self.assert_invalid(snapshot)

    def test_invalid_aliases_and_current(self):
        invalid = (None, 1, True, [], {}, "", "0" * 15, "0" * 17,
                   "ABCDEF0123456789", "g" * 16, "０" * 16,
                   A + "\n", " " + A, A[:-1] + " ")
        for value in invalid:
            with self.subTest(value=value):
                self.assert_invalid({"sessions": [], "disconnected": []}, value)
                for key in ("sessions", "disconnected"):
                    snapshot = {"sessions": [], "disconnected": []}
                    snapshot[key] = [value]
                    self.assert_invalid(snapshot)

    def test_overlap_rejected_even_if_current_is_unknown(self):
        self.assert_invalid({"sessions": [A], "disconnected": [A]}, C)


if __name__ == "__main__":
    unittest.main()
