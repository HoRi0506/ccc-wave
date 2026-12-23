"""Duplicate JSON keys in the worker policy must fail closed."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import codex_catalog
import worker_policy


def duplicate_root(text):
    return text.replace("{", '{"small": "stale", ', 1)


def duplicate_nested(text):
    marker = '"codex": {'
    return text.replace(marker, marker + '"model": "stale", ', 1)


MUTATIONS = {"root small": duplicate_root, "codex model": duplicate_nested}
OPERATIONS = {
    "read": lambda: worker_policy.read(),
    "set_profile": lambda: worker_policy.set_profile(
        "gpt-6.1-sol", "high", "medium"
    ),
}


class DuplicatePolicyTest(unittest.TestCase):
    def check(self, mutate, operation):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "worker-policy.json"
            with mock.patch.object(worker_policy, "PATH", path), mock.patch.object(
                codex_catalog, "available", return_value=None
            ):
                defaults = worker_policy.defaults()
                valid = json.dumps(defaults)
                path.write_text(valid, encoding="utf-8")
                worker_policy.read()  # The unmodified policy must be accepted.

                malformed = mutate(valid)
                self.assertNotEqual(malformed, valid)
                # Last key wins, so duplication is the only defect.
                self.assertEqual(json.loads(malformed), json.loads(valid))
                original = malformed.encode("utf-8")
                path.write_bytes(original)

                with self.assertRaises(ValueError):
                    operation()

                self.assertEqual(path.read_bytes(), original)
                self.assertEqual(list(Path(temp).iterdir()), [path])

    def test_duplicate_keys_are_rejected_without_writes(self):
        for mutation, mutate in MUTATIONS.items():
            for name, operation in OPERATIONS.items():
                with self.subTest(mutation=mutation, operation=name):
                    self.check(mutate, operation)


if __name__ == "__main__":
    unittest.main()
