"""Offline tests for the explicit ``policy set MODEL CODEX_EFFORT CLAUDE_EFFORT``."""

import json
import os
import stat
import tempfile
import unittest
from itertools import product
from pathlib import Path
from unittest.mock import patch

import assignment
import codex_catalog
import worker_policy


CATALOG = {
    "gpt-6.1-sol": ("high", "xhigh"),
    "gpt-6.2-sol": ("high", "xhigh"),
}
MODELS = ("gpt-6.1-sol", "gpt-6.2-sol")
PAIRS = (("high", "medium"), ("xhigh", "high"))
VALID = ("gpt-6.2-sol", "xhigh", "high")


def is_profile(value):
    return isinstance(value, dict) and {"provider", "model", "effort"} <= set(value)


def profiles(value, provider):
    """Collect every profile of one provider, wherever the policy stores it."""
    if is_profile(value):
        return [value] if value["provider"] == provider else []
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, (list, tuple)):
        return [found for item in value for found in profiles(item, provider)]
    return []


def unrelated(value):
    """Copy a policy without the only fields the command may change."""
    if is_profile(value):
        dropped = {"effort"}
        if value["provider"] == "codex":
            dropped.add("model")
        return {key: item for key, item in value.items() if key not in dropped}
    if isinstance(value, dict):
        return {key: unrelated(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [unrelated(item) for item in value]
    return value


class PolicySetTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.path = self.root / "worker-policy.json"
        path_patch = patch.object(worker_policy, "PATH", self.path)
        path_patch.start()
        self.addCleanup(path_patch.stop)
        catalog_patch = patch.object(codex_catalog, "available", return_value=dict(CATALOG))
        self.available = catalog_patch.start()
        self.addCleanup(catalog_patch.stop)

    def write_policy(self, path=None):
        path = path or self.path
        policy = worker_policy.defaults()
        policy["small"] = "codex"
        policy["allow_fallback"] = True
        path.write_text(json.dumps(policy), encoding="utf-8")
        path.chmod(0o600)
        return policy

    def entries(self):
        # A persistent lock file is legitimate; any other extra entry is a leak.
        return sorted(
            item.name for item in self.root.iterdir() if not item.name.endswith(".lock")
        )

    def assert_profile(self, policy, model, codex_effort, claude_effort):
        codex = profiles(policy, "codex")
        claude = profiles(policy, "claude")
        self.assertTrue(codex, "policy has no codex profile")
        self.assertTrue(claude, "policy has no claude profile")
        self.assertEqual(
            {(item["model"], item["effort"]) for item in codex}, {(model, codex_effort)}
        )
        self.assertEqual({item["effort"] for item in claude}, {claude_effort})
        self.assertEqual(
            [item["model"] for item in claude],
            [item["model"] for item in profiles(worker_policy.defaults(), "claude")],
        )

    def assert_refused(self, arguments, errors=ValueError):
        """The command fails and leaves the regular policy file untouched."""
        before = self.path.read_bytes()
        mode = stat.S_IMODE(self.path.stat().st_mode)
        entries = self.entries()
        with self.assertRaises(errors):
            assignment.command(arguments)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), mode)
        self.assertEqual(self.entries(), entries)

    def assert_symlink_refused(self, target):
        self.path.symlink_to(target)
        entries = self.entries()
        with self.assertRaises((ValueError, OSError)):
            assignment.command(["policy", "set", *VALID])
        self.assertTrue(self.path.is_symlink())
        self.assertEqual(self.entries(), entries)

    def test_command_changes_only_requested_fields(self):
        for options, model, pair in product((None, CATALOG), MODELS, PAIRS):
            with self.subTest(catalog=options is not None, model=model, pair=pair):
                self.available.return_value = options
                request = (model, *pair)
                original = self.write_policy()
                before = worker_policy.read()
                result = assignment.command(["policy", "set", *request])
                effective = result["effective"]
                self.assert_profile(effective, *request)
                self.assertEqual(unrelated(effective), unrelated(before))
                self.assertEqual(effective["small"], "codex")
                self.assertIs(effective["allow_fallback"], True)
                stored = json.loads(self.path.read_text(encoding="utf-8"))
                self.assert_profile(stored, *request)
                self.assertEqual(unrelated(stored), unrelated(original))
                self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
                self.assertEqual(self.entries(), [self.path.name])

    def test_result_matches_policy_query(self):
        self.write_policy()
        defaults = worker_policy.defaults()
        # The default codex model follows the persisted preferred model.
        defaults["codex"] = {**defaults["codex"], "model": VALID[0]}
        result = assignment.command(["policy", "set", *VALID])
        self.assertEqual(result, assignment.command(["policy"]))
        self.assertEqual(result, {
            "path": str(self.path),
            "defaults": defaults,
            "effective": worker_policy.read(),
            "model_calls": 0,
        })
        self.assertEqual(worker_policy.defaults(), defaults)

    def test_set_profile_returns_effective_policy(self):
        self.write_policy()
        result = worker_policy.set_profile(*VALID)
        self.assertIsInstance(result, dict)
        self.assertEqual(result, worker_policy.read())
        self.assert_profile(result, *VALID)

    def test_missing_file_is_created_from_defaults(self):
        result = assignment.command(["policy", "set", *VALID])
        self.assert_profile(result["effective"], *VALID)
        self.assertEqual(
            unrelated(result["effective"]), unrelated(worker_policy.defaults())
        )
        self.assertTrue(self.path.is_file())
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.assertEqual(self.entries(), [self.path.name])

    def test_malformed_commands_are_refused(self):
        self.write_policy()
        for arguments in (
            ["policy", "set"],
            ["policy", "set", "gpt-6.2-sol"],
            ["policy", "set", "gpt-6.2-sol", "xhigh"],
            ["policy", "set", *VALID, "extra"],
            ["policy", "SET", *VALID],
            ["policy", "reset", *VALID],
            ["policy", *VALID],
        ):
            with self.subTest(arguments=arguments):
                self.assert_refused(arguments)

    def test_unknown_models_are_refused_even_if_listed(self):
        self.write_policy()
        for model in (
            "", "gpt-6.2", "GPT-6.2-SOL", "gpt-6.2-sol ", "gpt-6.3-sol", "claude-opus-5-6"
        ):
            for options in (None, {**CATALOG, model: ("high", "xhigh")}):
                with self.subTest(model=model, catalog=options is not None):
                    self.available.return_value = options
                    self.assert_refused(["policy", "set", model, "xhigh", "high"])

    def test_unsupported_effort_pairs_are_refused(self):
        self.write_policy()
        for pair in (
            ("high", "high"), ("xhigh", "medium"), ("medium", "medium"),
            ("high", "low"), ("xhigh", "xhigh"), ("medium", "high"),
            ("HIGH", "medium"), ("", ""),
        ):
            with self.subTest(pair=pair):
                self.assert_refused(["policy", "set", "gpt-6.2-sol", *pair])

    def test_model_missing_from_catalog_is_refused(self):
        self.write_policy()
        for model in MODELS:
            with self.subTest(model=model):
                self.available.return_value = {
                    name: efforts for name, efforts in CATALOG.items() if name != model
                }
                self.assert_refused(["policy", "set", model, "high", "medium"])

    def test_refused_request_does_not_create_a_file(self):
        for arguments in (
            ("gpt-6.3-sol", "xhigh", "high"),
            ("gpt-6.2-sol", "high", "high"),
        ):
            with self.subTest(arguments=arguments):
                with self.assertRaises(ValueError):
                    worker_policy.set_profile(*arguments)
                self.assertEqual(self.entries(), [])

    def test_symlink_is_refused_without_touching_target(self):
        target = self.root / "target.json"
        self.write_policy(target)
        before = target.read_bytes()
        self.assert_symlink_refused(target)
        self.assertEqual(target.read_bytes(), before)

    def test_dangling_symlink_is_refused(self):
        target = self.root / "absent.json"
        self.assert_symlink_refused(target)
        self.assertFalse(target.exists())
        self.assertEqual(self.entries(), [self.path.name])

    def test_invalid_existing_file_is_preserved(self):
        for content in ("", "{", "[]"):
            with self.subTest(content=content):
                self.path.write_text(content, encoding="utf-8")
                self.path.chmod(0o600)
                self.assert_refused(["policy", "set", *VALID], (ValueError, OSError))

    def test_failed_replace_preserves_original_and_cleans_up(self):
        self.write_policy()
        with patch.object(os, "replace", side_effect=OSError("replace failed")) as replace:
            self.assert_refused(["policy", "set", *VALID], OSError)
        replace.assert_called()


if __name__ == "__main__":
    unittest.main()
