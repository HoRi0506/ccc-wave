"""Contract between reuse.selection and the native ccc_retry_plan binding."""
import unittest
from unittest import mock

import retry_lanes
import reuse


PLAN_CALL = mock.call("ccc_retry_plan", 3, 0, 0, 0x70021, 6, 0, 0)
SELECTED = ((1,), {3})
REJECTED = ((), set())


def make_record():
    nodes = [{"id": name, "depends_on": []} for name in "abc"]
    return {"draft": {"table": {"nodes": nodes, "groups": [["a", "b", "c"]]}}}


def make_rows():
    return [
        ("work", 1, 0, "verified"),
        ("review", 1, 0, "verified"),
        ("work", 2, 0, "pending"),
        ("work", 3, 0, "failed"),
    ]


class RetryPlanSelectionTest(unittest.TestCase):
    def select(self, **behavior):
        with mock.patch.object(retry_lanes, "call", **behavior) as native:
            result = reuse.selection(make_record(), make_rows(), 3)
        return result, native.call_args_list

    def test_native_plan_is_decoded_from_one_call(self):
        result, calls = self.select(return_value=0x401)
        self.assertEqual(result, SELECTED)
        self.assertEqual(calls, [PLAN_CALL])

    def test_invalid_native_plan_rejects_carry_without_recompute(self):
        # The legacy path would give SELECTED, so REJECTED also rules it out.
        for value in (True, 1.0, -1, 0x101, 0x10000, 0x408):
            with self.subTest(value=repr(value)):
                result, calls = self.select(return_value=value)
                self.assertEqual(result, REJECTED)
                self.assertEqual(calls, [PLAN_CALL])

    def test_native_error_rejects_carry_without_recompute(self):
        result, calls = self.select(side_effect=RuntimeError("native failure"))
        self.assertEqual(result, REJECTED)
        self.assertEqual(calls, [PLAN_CALL])

    def test_missing_binding_uses_legacy_selection(self):
        # Legacy may probe other bindings; every one of them is missing too.
        result, calls = self.select(return_value=None)
        self.assertEqual(result, SELECTED)
        self.assertEqual(calls[:1], [PLAN_CALL])
        self.assertEqual(calls.count(PLAN_CALL), 1)


if __name__ == "__main__":
    unittest.main()
