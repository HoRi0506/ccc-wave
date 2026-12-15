import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'wave'))
import unittest

from lane_order import exit_code, order_code

A = {"id": "a", "x": 1}
B = {"id": "b"}


class OrderCodeTests(unittest.TestCase):
    def test_single(self):
        self.assertEqual(order_code([A], [["a"]]), 0)

    def test_parallel(self):
        self.assertEqual(order_code([A, B], [["a", "b"]]), 0)
        self.assertEqual(order_code([A, B], [["b", "a"]]), 0)

    def test_forward(self):
        self.assertEqual(order_code([A, B], [["a"], ["b"]]), 1)

    def test_reverse(self):
        self.assertEqual(order_code([A, B], [["b"], ["a"]]), 2)
        self.assertEqual(order_code([B, A], [["a"], ["b"]]), 2)

    def test_invalid_nodes(self):
        bad = [
            None, (), [], (A,), [A, B, {"id": "c"}], [("id", "a")],
            [{}], [{"id": ""}], [{"id": 1}], [{"id": True}],
            [{"id": None}], [A, {"id": "a"}], "a", {"id": "a"},
        ]
        for nodes in bad:
            with self.subTest(nodes=nodes):
                with self.assertRaises(ValueError):
                    order_code(nodes, [["a"]])

    def test_invalid_groups_single(self):
        bad = [
            None, [], (["a"],), [("a",)], [[]], [["a"], []],
            [["a", "a"]], [["a"], ["a"]], [["b"]], [["a", "b"]],
            [[1]], [[True]], "a", ["a"], [[["a"]]],
        ]
        for groups in bad:
            with self.subTest(groups=groups):
                with self.assertRaises(ValueError):
                    order_code([A], groups)

    def test_invalid_groups_pair(self):
        bad = [
            [["a"]], [["b"]], [["a", "b", "c"]], [["a"], ["c"]],
            [["a", "b"], ["a"]], [["a"], ["b"], []], [["a"], ["a"]],
            [["a", "a"]], [["a"], ("b",)], [["a", None]], [],
            [["a"], ["b", "a"]],
        ]
        for groups in bad:
            with self.subTest(groups=groups):
                with self.assertRaises(ValueError):
                    order_code([A, B], groups)


class ExitCodeTests(unittest.TestCase):
    def test_outcomes(self):
        self.assertEqual(exit_code(False, False), 0)
        self.assertEqual(exit_code(False, True), 0)
        self.assertEqual(exit_code(True, False), 1)
        self.assertEqual(exit_code(True, True), 2)

    def test_invalid(self):
        bad = [(0, False), (1, True), (True, 0), (None, False),
               (False, None), ("true", True), (True, ""), ([], False)]
        for recovered, remaining in bad:
            with self.subTest(recovered=recovered, remaining=remaining):
                with self.assertRaises(ValueError):
                    exit_code(recovered, remaining)


if __name__ == "__main__":
    unittest.main()
