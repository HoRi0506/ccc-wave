import copy
import json
import unittest

from prompt_bytes import prompt_bytes


class ReviewOrderTests(unittest.TestCase):
    CONTRACT = "Preserve every input value."

    def _unique_object(self, pairs):
        result = {}
        for key, value in pairs:
            self.assertNotIn(key, result, "Duplicate JSON member: " + key)
            result[key] = value
        return result

    def _encode(self, data, **kwargs):
        before = copy.deepcopy(data)
        before_json = json.dumps(data, ensure_ascii=False)
        payload = prompt_bytes(self.CONTRACT, data, **kwargs)
        self.assertEqual(data, before, "prompt_bytes mutated its input")
        self.assertEqual(
            json.dumps(data, ensure_ascii=False),
            before_json,
            "prompt_bytes mutated input values or key order",
        )
        self.assertIsInstance(payload, bytes)
        decoded = json.loads(
            payload.decode("utf-8"), object_pairs_hook=self._unique_object
        )
        self.assertEqual(list(decoded), ["contract", "input"])
        self.assertEqual(decoded["contract"], self.CONTRACT)
        self.assertEqual(decoded["input"], before)
        compact = json.dumps(decoded, ensure_ascii=False, separators=(",", ":"))
        self.assertEqual(payload, compact.encode("utf-8"))
        return payload

    def _assert_reusable_prefix(self, data, stable_key, **kwargs):
        before = copy.deepcopy(data)
        before_json = json.dumps(data, ensure_ascii=False)
        changed = copy.deepcopy(data)
        changed["assignment"]["sha256"] = "b" * 64
        changed["plan_digest"] = "d" * 64
        first = self._encode(data, **kwargs)
        second = self._encode(changed, **kwargs)
        self.assertEqual(data, before)
        self.assertEqual(json.dumps(data, ensure_ascii=False), before_json)
        self.assertNotEqual(first, second)

        for payload in (first, second):
            keys = list(json.loads(payload)["input"])
            self.assertLess(keys.index(stable_key), keys.index("assignment"))
            self.assertEqual(keys[-1], "plan_digest")

        prefix_length = next(
            (index for index, pair in enumerate(zip(first, second))
             if pair[0] != pair[1]),
            min(len(first), len(second)),
        )
        prefix = first[:prefix_length]
        stable_value = json.loads(first)["input"][stable_key]
        stable_member = (
            json.dumps(stable_key) + ":"
            + json.dumps(stable_value, ensure_ascii=False, separators=(",", ":"))
        ).encode("utf-8")
        self.assertIn(stable_member, prefix)
        self.assertTrue(prefix.startswith(b'{"contract":'))
        return first

    @staticmethod
    def _peer_data(original_size):
        return {
            "assignment": {
                "sha256": "a" * 64,
                "context": {"scope_key": "node-a"},
            },
            "plan_digest": "c" * 64,
            "task": {"files": ["a.py"]},
            "originals": {"a.py": "O" * original_size},
            "candidate": {"files": {"a.py": "candidate-only: value = 2\n"}},
        }

    def test_odyssey_plan_precedes_assignment_and_survives_hash_changes(self):
        data = {
            "assignment": {
                "sha256": "a" * 64,
                "role_id": "codex-worker",
                "instructions": "Implement the assigned task.",
                "context": {"nodes": [{"scope_key": "node-a"}]},
            },
            "plan_digest": "c" * 64,
            "roles": [
                {"role_id": "codex-worker", "instructions": "Implement."},
                {"role_id": "peer-reviewer", "instructions": "Review."},
            ],
            "verification": "Run unit tests.",
            "plan": {
                "mode": "code",
                "tasks": [
                    {
                        "id": "node-a",
                        "files": ["a.py"],
                        "question": "Update the assigned file.",
                    }
                ],
            },
        }
        self._assert_reusable_prefix(data, "plan")

    def test_large_peer_candidate_precedes_assignment_for_each_provider(self):
        for provider in ("codex", "claude"):
            with self.subTest(review_provider=provider):
                data = self._peer_data(5000)
                self.assertEqual(len(data["originals"]["a.py"]), 5000)
                payload = self._assert_reusable_prefix(
                    data, "candidate", review_provider=provider
                )
                self.assertGreater(len(payload), 4096)
                for content in (
                    data["originals"]["a.py"],
                    data["candidate"]["files"]["a.py"],
                ):
                    literal = json.dumps(content, ensure_ascii=False).encode("utf-8")
                    self.assertEqual(payload.count(literal), 1)

    def test_small_peer_assignment_still_precedes_candidate(self):
        for provider in ("codex", "claude"):
            with self.subTest(review_provider=provider):
                data = self._peer_data(64)
                payload = self._encode(data, review_provider=provider)
                self.assertLess(len(payload), 4096)
                keys = list(json.loads(payload)["input"])
                self.assertLess(keys.index("assignment"), keys.index("candidate"))


if __name__ == "__main__":
    unittest.main()
