import copy
import json
import pathlib
import subprocess
import sys
import unittest
from unittest import mock

import cache_matched
import transfer_report

SCRIPT = pathlib.Path(cache_matched.__file__).resolve()


def make_row(pair="p1", arm="baseline", **changes):
    row = {
        "pair": pair,
        "provider": "claude",
        "arm": arm,
        "mode": "full",
        "input": 100,
        "cached": 40,
        "output": 10,
        "cost": 5,
    }
    row.update(changes)
    return row


def make_pair(pair="p1", offered=None, **changes):
    second = {"mode": "delta", "input": 80, **changes, **(offered or {})}
    return [make_row(pair, **changes), make_row(pair, "offered", **second)]


class ReportTests(unittest.TestCase):
    def summary(self, rows, provider="claude"):
        return cache_matched.report(rows)["providers"][provider]

    def assert_counts(self, summary, matched, mismatch, excluded):
        self.assertEqual(
            set(summary), {"matched", "mismatch", "excluded", "aggregate"}
        )
        self.assertEqual(
            (summary["matched"], summary["mismatch"], summary["excluded"]),
            (matched, mismatch, excluded),
        )

    def test_matched_pair_is_aggregated(self):
        rows = make_pair()
        summary = self.summary(rows)
        self.assert_counts(summary, 1, 0, 0)
        self.assertEqual(summary["aggregate"], transfer_report.report(rows))

    def test_zero_cached_counts_match(self):
        self.assert_counts(self.summary(make_pair(cached=0)), 1, 0, 0)

    def test_unknown_cost_does_not_affect_matching(self):
        rows = make_pair(cost=None)
        summary = self.summary(rows)
        self.assert_counts(summary, 1, 0, 0)
        self.assertEqual(summary["aggregate"], transfer_report.report(rows))

    def test_off_by_one_cached_count_is_mismatch(self):
        summary = self.summary(make_pair(offered={"cached": 41}))
        self.assert_counts(summary, 0, 1, 0)
        self.assertIsNone(summary["aggregate"])

    def test_missing_either_arm_is_excluded(self):
        for arm in cache_matched.ARMS:
            with self.subTest(arm=arm):
                summary = self.summary([make_row(arm=arm)])
                self.assert_counts(summary, 0, 0, 1)
                self.assertIsNone(summary["aggregate"])

    def test_invalid_baseline_mode_is_rejected(self):
        for mode in ("invalid", "delta", "mixed"):
            with self.subTest(mode=mode):
                rows = make_pair()
                rows[0]["mode"] = mode
                with self.assertRaises(ValueError) as caught:
                    cache_matched.report(rows)
                self.assertEqual(
                    str(caught.exception), cache_matched.ROWS_ERROR
                )

    def test_invalid_offered_mode_is_excluded(self):
        rows = make_pair(offered={"mode": "invalid"})
        summary = self.summary(rows)
        self.assert_counts(summary, 0, 0, 1)
        self.assertIsNone(summary["aggregate"])

    def test_exclusion_takes_precedence_over_mismatch(self):
        rows = make_pair(offered={"cached": 41, "mode": "invalid"})
        self.assert_counts(self.summary(rows), 0, 0, 1)

    def test_aggregate_uses_only_matched_rows(self):
        matched = make_pair("p1") + make_pair("p2", cached=7)
        rows = (
            make_pair("p3", offered={"cached": 1})
            + matched
            + [make_row("p4")]
            + make_pair("p5", offered={"mode": "invalid"})
        )
        summary = self.summary(rows)
        self.assert_counts(summary, 2, 1, 2)
        self.assertEqual(summary["aggregate"], transfer_report.report(matched))

    def test_same_pair_name_is_separate_per_provider(self):
        codex = make_pair(provider="codex", offered={"cached": 1})
        result = cache_matched.report(codex + make_pair())["providers"]
        self.assertEqual(set(result), {"claude", "codex"})
        self.assert_counts(result["claude"], 1, 0, 0)
        self.assert_counts(result["codex"], 0, 1, 0)

    def test_arms_split_across_providers_are_not_joined(self):
        rows = [make_row(), make_row(arm="offered", provider="codex")]
        self.assert_counts(self.summary(rows), 0, 0, 1)
        self.assert_counts(self.summary(rows, "codex"), 0, 0, 1)

    def test_row_order_does_not_change_result(self):
        rows = make_pair("p1") + make_pair("p2", offered={"cached": 3})
        self.assertEqual(
            cache_matched.report(rows), cache_matched.report(rows[::-1])
        )

    def test_no_rows_accepted_by_validator_gives_no_providers(self):
        with mock.patch.object(
            transfer_report, "report", return_value={"providers": {}}
        ) as validator:
            self.assertEqual(cache_matched.report([]), {"providers": {}})
        validator.assert_called_once_with([])

    def test_input_is_not_mutated(self):
        rows = make_pair("p1") + make_pair("p2", offered={"cached": 1})
        before = copy.deepcopy(rows)
        cache_matched.report(rows)
        self.assertEqual(rows, before)

    def test_pair_ids_are_not_reported(self):
        rows = make_pair("secret-a") + make_pair(
            "secret-b", offered={"cached": 1}
        )
        self.assertNotIn("secret", json.dumps(cache_matched.report(rows)))

    def test_invalid_rows_raise_fixed_error(self):
        cases = {
            "not a list": {"secret": 1},
            "tuple": tuple(make_pair()),
            "non-dict row": ["secret"],
            "empty pair": [make_row("")],
            "provider": [make_row(provider="secret")],
            "arm": [make_row(arm="secret")],
            "mode": [make_row(mode="secret")],
            "cached above input": [make_row("secret", cached=101)],
            "negative output": [make_row("secret", output=-1)],
            "negative cost": [make_row("secret", cost=-1)],
            "duplicate arm": [make_row("secret"), make_row("secret")],
        }
        for name, rows in cases.items():
            with self.subTest(name=name):
                with self.assertRaises(ValueError) as caught:
                    cache_matched.report(rows)
                self.assertEqual(
                    str(caught.exception), cache_matched.ROWS_ERROR
                )


class CliTests(unittest.TestCase):
    def run_cli(self, data):
        return subprocess.run(
            [sys.executable, "-B", str(SCRIPT)],
            input=data,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=60,
            check=False,
        )

    def assert_failure(self, data, message):
        result = self.run_cli(data)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, b"")
        self.assertEqual(result.stderr.decode().strip(), f"error: {message}")

    def test_success(self):
        rows = make_pair()
        result = self.run_cli(json.dumps(rows).encode())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, b"")
        # Round-trip the expectation so it is compared as JSON data.
        expected = json.loads(json.dumps(cache_matched.report(rows)))
        self.assertEqual(json.loads(result.stdout), expected)

    def test_bad_json_has_fixed_error(self):
        row = json.dumps(make_row())
        cases = {
            "empty": b"",
            "malformed": b'[{"secret":',
            "trailing data": b"[] secret",
            "invalid utf-8": b'["\xff"]',
            "constant": b"[NaN]",
            "duplicate key": f'[{row[:-1]}, "pair": "secret"}}]'.encode(),
            "nested duplicate": b'[{"a": {"secret": 1, "secret": 1}}]',
        }
        for name, data in cases.items():
            with self.subTest(name=name):
                self.assert_failure(data, cache_matched.JSON_ERROR)

    def test_invalid_rows_have_fixed_error(self):
        for rows in ({"secret": 1}, [make_row("secret", cached=101)]):
            with self.subTest(rows=rows):
                self.assert_failure(
                    json.dumps(rows).encode(), cache_matched.ROWS_ERROR
                )


if __name__ == "__main__":
    unittest.main()
