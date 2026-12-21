"""Deterministic offline checks; run with unittest discovery in this directory."""

import json
from pathlib import Path
import subprocess
import sys
import unittest

import transfer_report


def row(**changes):
    result = {
        "pair": "private-pair", "provider": "codex", "arm": "baseline",
        "mode": "full", "input": 100, "cached": 20, "output": 20, "cost": 100,
    }
    result.update(changes)
    return result


def summary(rows, provider="codex"):
    return transfer_report.report(rows)["providers"][provider]


class ReportTests(unittest.TestCase):
    def assert_invalid(self, rows):
        with self.assertRaises(ValueError) as caught:
            transfer_report.report(rows)
        self.assertEqual(str(caught.exception), "Invalid measurements.")

    def test_empty_schema(self):
        totals = {"input": 0, "cached": 0, "output": 0, "total": 0, "cost": None}
        expected = {
            "offered_count": 0,
            "delta_use_count": 0, "delta_use_fraction": None,
            "full_fallback_count": 0, "full_fallback_fraction": None,
            "invalid_count": 0, "invalid_fraction": None,
            "unpaired_count": 0, "paired_count": 0,
            "paired_totals": {"baseline": totals, "offered": totals},
            "savings": {"total": None, "output": None, "cost": None},
        }
        self.assertEqual(transfer_report.report([]), {
            "providers": {"codex": expected, "claude": expected},
        })

    def test_totals_signed_savings_and_no_mutation(self):
        rows = [row(), row(arm="offered", mode="mixed", input=50,
                           cached=40, output=30, cost=120)]
        before = json.dumps(rows, sort_keys=True)
        result = summary(rows)
        self.assertEqual(result["paired_count"], 1)
        self.assertEqual(result["paired_totals"], {
            "baseline": {"input": 100, "cached": 20, "output": 20,
                         "total": 120, "cost": 100},
            "offered": {"input": 50, "cached": 40, "output": 30,
                        "total": 80, "cost": 120},
        })
        self.assertAlmostEqual(result["savings"]["total"], 1 - 80 / 120)
        self.assertEqual(result["savings"]["output"], -0.5)
        self.assertAlmostEqual(result["savings"]["cost"], -0.2)
        self.assertEqual(json.dumps(rows, sort_keys=True), before)
        self.assertNotIn("private-pair", json.dumps(result))
        self.assertEqual(transfer_report.report(rows),
                         transfer_report.report(list(reversed(rows))))

    def test_offered_denominator_and_unpaired_definition(self):
        rows = [
            row(pair="delta"), row(pair="delta", arm="offered", mode="delta"),
            row(pair="mixed", arm="offered", mode="mixed"),
            row(pair="full", arm="offered"),
            row(pair="invalid"),
            row(pair="invalid", arm="offered", mode="invalid", cost=None),
            row(pair="baseline-only", cost=None),
        ]
        result = summary(rows)
        self.assertEqual(result["offered_count"], 4)
        self.assertEqual(result["delta_use_count"], 2)
        self.assertEqual(result["delta_use_fraction"], 0.5)
        self.assertEqual(result["full_fallback_count"], 1)
        self.assertEqual(result["full_fallback_fraction"], 0.25)
        self.assertEqual(result["invalid_count"], 1)
        self.assertEqual(result["invalid_fraction"], 0.25)
        self.assertEqual(result["unpaired_count"], 3)
        self.assertEqual(result["paired_count"], 1)
        self.assertEqual(result["paired_totals"]["baseline"]["cost"], 100)
        self.assertEqual(result["paired_totals"]["offered"]["total"], 120)

    def test_provider_partition_and_multiple_pairs(self):
        rows = [row(), row(arm="offered", mode="delta")]
        rows += [row(provider="claude", input=10, cached=0),
                 row(provider="claude", arm="offered", input=5, cached=0)]
        rows += [row(pair="second"), row(pair="second", arm="offered")]
        result = transfer_report.report(rows)["providers"]
        self.assertEqual(result["codex"]["paired_count"], 2)
        self.assertEqual(result["codex"]["paired_totals"]["baseline"]["input"], 200)
        self.assertEqual(result["claude"]["paired_count"], 1)
        self.assertEqual(result["claude"]["paired_totals"]["offered"]["input"], 5)

    def test_unknown_cost_taints_both_totals_only_for_eligible_pairs(self):
        for arm in ("baseline", "offered"):
            with self.subTest(arm=arm):
                rows = [row(), row(arm="offered", mode="delta"),
                        row(pair="other"), row(pair="other", arm="offered")]
                rows[0 if arm == "baseline" else 1]["cost"] = None
                result = summary(rows)
                for totals in result["paired_totals"].values():
                    self.assertIsNone(totals["cost"])
                    self.assertEqual(totals["total"], 240)
                self.assertIsNone(result["savings"]["cost"])
                self.assertEqual(result["savings"]["total"], 0)

    def test_zero_baselines_and_known_zero_cost(self):
        rows = [row(input=0, cached=0, output=0, cost=0),
                row(arm="offered", input=1, cached=1, output=2, cost=3)]
        result = summary(rows)
        self.assertEqual(result["savings"],
                         {"total": None, "output": None, "cost": None})
        self.assertEqual(result["paired_totals"]["baseline"]["cost"], 0)
        rows[0]["cost"] = 5
        rows[1]["cost"] = 0
        self.assertEqual(summary(rows)["savings"]["cost"], 1)

    def test_no_eligible_pairs(self):
        cases = [[row()], [row(arm="offered")],
                 [row(), row(arm="offered", mode="invalid")]]
        for rows in cases:
            with self.subTest(rows=rows):
                result = summary(rows)
                self.assertEqual(result["paired_count"], 0)
                for totals in result["paired_totals"].values():
                    self.assertEqual(totals, {"input": 0, "cached": 0,
                                             "output": 0, "total": 0, "cost": None})

    def test_large_counts_and_opaque_identifiers(self):
        huge = 10 ** 100
        rows = [row(pair=" \n\u2603", input=huge, cached=huge, output=huge),
                row(pair=" \n\u2603", arm="offered", input=huge,
                    cached=0, output=huge)]
        self.assertEqual(summary(rows)["paired_totals"]["baseline"]["total"],
                         2 * huge)
        self.assertEqual(summary(rows)["savings"]["total"], 0)

    def test_invalid_containers_and_fields(self):
        for value in (None, {}, (), "[]", 1, True, [None], [[]], [1]):
            with self.subTest(value=value):
                self.assert_invalid(value)
        for field in row():
            missing = row()
            del missing[field]
            with self.subTest(missing=field):
                self.assert_invalid([missing])
        self.assert_invalid([row(secret_identifier="do-not-echo")])
        for field, values in {
            "pair": ("", None, 1, True, []),
            "provider": ("other", "CODEX", None, []),
            "arm": ("other", None, []),
            "mode": ("other", None, []),
        }.items():
            for value in values:
                with self.subTest(field=field, value=value):
                    self.assert_invalid([row(**{field: value})])
        for mode in ("delta", "mixed", "invalid"):
            self.assert_invalid([row(mode=mode)])

    def test_invalid_numbers_and_duplicate_arms(self):
        for field in ("input", "cached", "output", "cost"):
            for value in (True, False, -1, 1.0, "1", [], float("nan")):
                with self.subTest(field=field, value=value):
                    self.assert_invalid([row(**{field: value})])
            if field != "cost":
                self.assert_invalid([row(**{field: None})])
        self.assert_invalid([row(input=19, cached=20)])
        self.assert_invalid([row(), row()])
        self.assert_invalid([row(arm="offered"),
                             row(arm="offered", mode="invalid")])


class CliTests(unittest.TestCase):
    def run_cli(self, text):
        return subprocess.run(
            [sys.executable, "-B", str(Path(__file__).with_name("transfer_report.py"))],
            input=text, text=True, capture_output=True, check=False,
        )

    def test_success(self):
        rows = [row(), row(arm="offered", mode="delta")]
        result = self.run_cli(json.dumps(rows))
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stderr, "")
        self.assertEqual(json.loads(result.stdout), transfer_report.report(rows))
        self.assertTrue(result.stdout.endswith("\n"))
        self.assertNotIn("private-pair", result.stdout)

    def test_clean_rejection(self):
        cases = ("", "[", "{}", "null", "[] []", "[NaN]", "[Infinity]",
                 "[" * 100000, "[" * 100000 + "]" * 100000,
                 '[{"pair":"secret","pair":"other"}]',
                 json.dumps([row(secret_identifier="do-not-echo")]),
                 json.dumps([row(), row()]))
        for index, text in enumerate(cases):
            with self.subTest(case=index):
                result = self.run_cli(text)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")
                self.assertEqual(result.stderr, "Invalid measurements.\n")


if __name__ == "__main__":
    unittest.main()
