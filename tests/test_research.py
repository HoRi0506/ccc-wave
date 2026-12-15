"""Tests use invented evidence and do not connect to the network."""
import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "wave/research.py"
SPEC = importlib.util.spec_from_file_location("ccc_research", SCRIPT)
research = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(research)

CONDITIONS = dict(dataset="COCO val2017", metric="AP@[.50:.95]", input="640x640",
                  hardware="GPU A", precision="fp16", batch="1")


def claim(**changes):
    data = dict(key="Detector A AP", value="40.5", url="https://example.org/report#A",
                published="2025-01-14", checked="2025-01-16", locator="Table 1",
                conditions=CONDITIONS.copy())
    return {**data, **changes}


def result(*claims):
    return dict(question="Which detectors?", claims=list(claims), limitations=[])


class ResearchTests(unittest.TestCase):
    def test_selective_conflict_ignores_other_facts(self):
        a = result(claim(), claim(key="runtime", value="CPU", conditions={}))
        b = result(claim(value="44.5", url="https://other.example.org/model-a"))
        b["question"] = "What are the operating conditions?"
        b["limitations"] = ["No power measurements"]
        before = copy.deepcopy([a, b])
        summary = research.merge("selective", [a, b])
        self.assertEqual(summary["review_ids"], [1, 3])
        self.assertEqual(summary["conflicts"], [[1, 3]])
        self.assertEqual(summary["claims"][2]["result"], 2)
        self.assertEqual(summary["limitations"], [[], b["limitations"]])
        self.assertEqual(summary["questions"], [a["question"], b["question"]])
        self.assertEqual(before, [a, b])
        self.assertEqual(research.merge("light", [a, b])["review_ids"], [])
        self.assertEqual(research.merge("full", [a, b])["review_ids"], [1, 2, 3])

    def test_duplicate_sources_and_confidence(self):
        items = [result(claim(), claim(url="https://EXAMPLE.org:443/report#B", critical=True),
                        claim(key="RAM", value="8 GiB", uncertain=True, conditions={},
                              url="https://example.net/notes", published=None))]
        data = research.merge("selective", items)
        self.assertEqual(data["duplicates"], [[1, 2]])
        self.assertEqual(data["repeated_sources"], [[1, 2]])
        self.assertEqual(data["review_ids"], [2, 3])
        self.assertIsNone(data["claims"][2]["published"])

    def test_each_benchmark_dimension_matters(self):
        for name in CONDITIONS:
            with self.subTest(dimension=name):
                altered = {**CONDITIONS, name: "other"}
                items = [result(claim(), claim(conditions=altered, value="45.0"))]
                out = research.merge("selective", items)
                self.assertEqual(out["incomparable"], [[1, 2]])
                self.assertEqual(out["conflicts"], [])
                del altered[name]
                with self.assertRaises(ValueError):
                    research.merge("light", items)

    def test_different_models_can_have_incomparable_scores(self):
        second = claim(key="Detector B AP", conditions={**CONDITIONS, "metric": "AP50"})
        rows = [result(claim(), second)]
        self.assertEqual(research.merge("light", rows)["incomparable"], [[1, 2]])

    def test_reject_invalid_result(self):
        rows = [result(claim())]
        for bad in ([], rows * 3, [None], [result()], [dict(result(claim()), question=" ")],
                    [dict(result(claim()), write="/tmp")], [dict(result(claim()), limitations=1)]):
            with self.assertRaises(ValueError):
                research.merge("light", bad)
        with self.assertRaises(ValueError):
            research.merge("ignore", rows)

    def test_required_fields_and_invalid_claims(self):
        for field in research.FIELDS:
            data = claim()
            del data[field]
            with self.assertRaises(ValueError):
                research.merge("light", [result(data)])
        for bad in (dict(published="2025-01-17"), dict(checked="2025-02-30"), dict(value=""),
                    dict(locator="  "), dict(url=None), dict(critical="false"), dict(id=8),
                    dict(conditions=[]), dict(published="20250101"), dict(checked="9999-01-01")):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                research.merge("light", [result(claim(**bad))])

    def test_url_rejections(self):
        for url in ("file:///tmp/data", "javascript:alert(1)", "http://example.org",
                    "https://[::1]/", "https://localhost", "https://foo.internal",
                    "https://example.org:8080", "https://x.example.org" + "@example.org",
                    "https://127.0.0.1", "https://2130706433", "https://example.org/\nabc",
                    "https://foo%40example.org", "https://bad.org\\evil.org"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                research.merge("light", [result(claim(url=url))])

    def test_cli_and_file_guards(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "results.json"
            path.write_text(json.dumps(result(claim())))
            command = [sys.executable, "-B", str(SCRIPT), "merge", "full", str(path)]
            self.assertEqual(json.loads(subprocess.check_output(command))["review_ids"], [1])
            link = path.with_name("link")
            link.symlink_to(path)
            with self.assertRaises(OSError):
                research.read_result(link)
            path.write_text('{"key":"a","key":"b"}')
            with self.assertRaises(ValueError):
                research.read_result(path)
            proc = subprocess.run(command, capture_output=True)
            self.assertEqual(proc.returncode, 2)
            self.assertEqual(proc.stdout, b"")
            self.assertIn(b"duplicate JSON key", proc.stderr)
            path.write_text(json.dumps(result(claim(url="file:///private/secret"))))
            rejected = subprocess.run(command, capture_output=True)
            self.assertIn(b"result 1, claim 1", rejected.stderr)
            self.assertNotIn(b"secret", rejected.stderr)
            path.write_bytes(b" " * (research.MAX_BYTES + 1))
            with self.assertRaises(ValueError):
                research.read_result(path)


if __name__ == "__main__":
    unittest.main()
