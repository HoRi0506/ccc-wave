"""Comprehensive tests for all non-redundant CCC Wave Antigravity MCP tools & MCP App."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

PLUGIN_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = PLUGIN_DIR.parent
SERVER_DIR = PLUGIN_DIR / "server"
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

import cross_review
from server import DASHBOARD_URI, build_server
import wave_bridge


class TestWaveBridge(unittest.TestCase):
    def test_wave_root_and_doctor(self) -> None:
        info = wave_bridge.wave_doctor()
        self.assertEqual(Path(info["wave_root"]), (REPO_ROOT / "wave").resolve())
        self.assertIn("claude", info["providers"])
        self.assertIn("codex", info["providers"])

    def test_scan_tools_context_map_query_and_checks_on_temp_python_project(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ccc-ag-proj-") as tmp:
            root = Path(tmp).resolve()
            (root / "math_util.py").write_text(
                "def c_to_f(c: float) -> float:\n    return c * 9 / 5 + 32\n",
                encoding="utf-8",
            )
            (root / "app.py").write_text(
                "from math_util import c_to_f\n\ndef main() -> float:\n    return c_to_f(0)\n",
                encoding="utf-8",
            )
            (root / "test_math.py").write_text(
                "import unittest\nfrom math_util import c_to_f\n\n"
                "class T(unittest.TestCase):\n"
                "    def test_zero(self):\n"
                "        self.assertEqual(c_to_f(0), 32)\n",
                encoding="utf-8",
            )

            scanned = wave_bridge.wave_scan(str(root))
            self.assertIn("python", scanned["languages"])
            self.assertEqual(scanned["languages"]["python"]["files"], 3)

            inspected = wave_bridge.wave_tools_inspect(str(root))
            self.assertIn("tools", inspected)
            self.assertIn("python3", inspected["tools"])

            verified = wave_bridge.wave_tools_verify(str(root), tools=["python3"])
            self.assertEqual(verified["state"], "verified")

            ctx = wave_bridge.wave_preview_context(str(root), ["app.py"], ["math_util.py", "test_math.py"])
            self.assertEqual(ctx["state"], "advisory")
            self.assertIn("math_util.py", ctx["suggested"])

            rmap = wave_bridge.wave_preview_map(str(root), 4096, ["app.py"], ["math_util.py", "test_math.py"])
            self.assertEqual(rmap["state"], "advisory")
            self.assertIn("math_util.py", rmap["selected"])

            sym = wave_bridge.wave_preview_symbol(str(root), "app.py", 4, 12, ["math_util.py", "test_math.py"])
            self.assertEqual(sym["state"], "advisory")
            self.assertEqual(sym["required"], ["app.py"])

            queried = wave_bridge.wave_query(str(root), "app.py", "references", 4, 12)
            self.assertEqual(queried["language"], "python")
            self.assertIn("engine", queried)

            checked = wave_bridge.wave_run_checks(str(root), ["math_util.py"])
            self.assertEqual(checked["state"], "verified")

            broken = wave_bridge.wave_run_checks(
                str(root),
                ["math_util.py"],
                overrides={"math_util.py": "def c_to_f(c: float) -> float:\n    return c * 2\n"},
            )
            self.assertEqual(broken["state"], "sinking")
            self.assertIn("9 / 5 + 32", (root / "math_util.py").read_text(encoding="utf-8"))

    def test_preview_graph_and_agent_skills(self) -> None:
        graph = wave_bridge.wave_preview_graph(
            [
                {"id": "parse", "depends_on": []},
                {"id": "validate", "depends_on": ["parse"]},
                {"id": "format", "depends_on": ["parse"]},
                {"id": "bundle", "depends_on": ["validate", "format"]},
            ]
        )
        self.assertEqual(graph["state"], "preview")
        self.assertEqual(graph["levels"], [["parse"], ["validate", "format"], ["bundle"]])

        with self.assertRaises(ValueError):
            wave_bridge.wave_preview_graph(
                [
                    {"id": "a", "depends_on": ["b"]},
                    {"id": "b", "depends_on": ["a"]},
                ]
            )

        skills = wave_bridge.wave_agent_skills(
            task_kind="repair",
            files=["src/a.py", "src/b.py"],
            context=["src/c.py"],
            include_guidance=True,
        )
        self.assertEqual(skills["count"], 8)
        self.assertTrue(1 <= len(skills["recommended"]) <= 3)
        for card_id in skills["recommended"]:
            self.assertIn(card_id, skills["guidance"])
            self.assertTrue(len(skills["guidance"][card_id]) > 10)

    def test_research_merge_detects_conflicts_and_incomparability(self) -> None:
        cond_a = {
            "dataset": "COCO",
            "metric": "mAP",
            "input": "640x640",
            "hardware": "A100",
            "precision": "FP16",
            "batch": "1",
        }
        cond_b = dict(cond_a, hardware="RTX4090")
        results = [
            {
                "question": "Compare latency",
                "limitations": ["Single run"],
                "claims": [
                    {
                        "key": "model_x_latency",
                        "value": "4.2ms",
                        "url": "https://example.org/paper-a",
                        "published": "2026-01-10",
                        "checked": "2026-12-01",
                        "locator": "Table 1",
                        "conditions": cond_a,
                        "critical": True,
                    }
                ],
            },
            {
                "question": "Compare latency",
                "limitations": [],
                "claims": [
                    {
                        "key": "model_x_latency",
                        "value": "6.0ms",
                        "url": "https://example.org/paper-b",
                        "published": "2026-02-10",
                        "checked": "2026-12-01",
                        "locator": "Table 2",
                        "conditions": cond_a,
                    },
                    {
                        "key": "model_x_latency",
                        "value": "3.1ms",
                        "url": "https://example.org/paper-c",
                        "published": "2026-03-10",
                        "checked": "2026-12-01",
                        "locator": "Section 4",
                        "conditions": cond_b,
                    },
                ],
            },
        ]
        merged = wave_bridge.wave_research_merge("selective", results)
        self.assertEqual(merged["conflicts"], [[1, 2]])
        self.assertEqual(merged["incomparable"], [[1, 3], [2, 3]])
        self.assertIn(1, merged["review_ids"])
        self.assertIn(2, merged["review_ids"])

    def test_resolve_docs_and_public_search_mocked(self) -> None:
        wave_bridge.ensure_wave_sys_path()
        import public_search

        sha = "a" * 40
        with mock.patch.object(public_search, "_read", return_value=[{"sha": sha}]):
            resolved = wave_bridge.wave_resolve_docs("HoRi0506/ccc-wave")
        self.assertEqual(resolved["commit"], sha)

        sample_md = "# Intro\nCCC Wave connects Codex and Claude.\nLine three.\n"
        with mock.patch.object(public_search, "_read", return_value=sample_md):
            found = wave_bridge.wave_public_search(
                catalog="github-docs",
                queries=["Codex and Claude"],
                choice=1,
                repo="HoRi0506/ccc-wave",
                commit=sha,
                paths=["README.md"],
            )
        self.assertEqual(found["count"], 1)
        self.assertIn(sha, found["sources"][0]["url"])

    def test_commit_subject(self) -> None:
        composed = wave_bridge.wave_commit_subject("compose", commit_type="feat", summary="add antigravity mcp server")
        self.assertEqual(composed["subject"], "feat: add antigravity mcp server")
        validated = wave_bridge.wave_commit_subject("validate", subject=composed["subject"])
        self.assertTrue(validated["valid"])


class TestCrossReview(unittest.TestCase):
    def test_dry_run_with_isolated_checks(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ccc-ag-rev-") as tmp:
            root = Path(tmp).resolve()
            (root / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
            (root / "test_calc.py").write_text(
                "import unittest\nfrom calc import add\n\n"
                "class T(unittest.TestCase):\n"
                "    def test_add(self):\n"
                "        self.assertEqual(add(1, 2), 3)\n",
                encoding="utf-8",
            )
            with mock.patch.object(cross_review, "_select_provider", return_value=("claude", "/usr/bin/claude")):
                res = cross_review.wave_cross_review(
                    review_type="code",
                    goal="Verify add handles integers",
                    subject="Reviewed add(a, b)",
                    provider="claude",
                    project_root=str(root),
                    files=["calc.py"],
                    run_isolated_checks=True,
                    dry_run=True,
                )
            self.assertTrue(res["dry_run"])
            self.assertEqual(res["provider"], "claude")
            self.assertEqual(res["check_report"]["state"], "verified")
            self.assertIn("calc.py", res["evidence_files"])
            self.assertIn("--tools", res["command_preview"])

    def test_mocked_claude_review_saves_receipt_and_feeds_dashboard(self) -> None:
        fake_stdout = json.dumps(
            {
                "session_id": "test-sess",
                "duration_ms": 1200,
                "total_cost_usd": 0.0123,
                "structured_output": {
                    "verdict": "pass",
                    "summary": "Found one subtle bug despite saying pass",
                    "must_fix": [
                        {
                            "location": "calc.py:2",
                            "issue": "Edge case missing",
                            "evidence": "returns a + b without None guard",
                            "suggested_fix": "validate inputs",
                        }
                    ],
                    "optional_improvements": [],
                    "unverified": [],
                },
            }
        )
        fake_proc = subprocess.CompletedProcess(args=["claude"], returncode=0, stdout=fake_stdout, stderr="")
        with tempfile.TemporaryDirectory(prefix="ccc-ag-data-") as data_dir:
            with (
                mock.patch.dict(os.environ, {"CCC_WAVE_DATA_DIR": data_dir, "ANTHROPIC_API_KEY": "sk-stale"}),
                mock.patch.object(cross_review, "_select_provider", return_value=("claude", "/usr/bin/claude")),
                mock.patch.object(cross_review.subprocess, "run", return_value=fake_proc) as mocked_run,
            ):
                receipt = cross_review.wave_cross_review(
                    review_type="plan",
                    goal="Refactor parser",
                    subject="Step 1: split lexer",
                    provider="claude",
                )
                self.assertNotIn("ANTHROPIC_API_KEY", mocked_run.call_args.kwargs["env"])
                self.assertEqual(receipt["review"]["verdict"], "revise")
                self.assertTrue(Path(receipt["receipt_path"]).is_file())

                fetched = cross_review.wave_get_review(receipt["review_id"])
                self.assertEqual(fetched["review_id"], receipt["review_id"])

                dash = cross_review.wave_dashboard_state(limit=5)
                self.assertEqual(dash["count"], 1)
                self.assertEqual(dash["selected_review"]["review_id"], receipt["review_id"])

    def test_mocked_codex_exec_review_reads_output_file(self) -> None:
        def fake_run(cmd, **kwargs):
            out_idx = cmd.index("-o") + 1
            schema_idx = cmd.index("--output-schema") + 1
            self.assertTrue(Path(cmd[schema_idx]).is_file())
            Path(cmd[out_idx]).write_text(
                json.dumps(
                    {
                        "verdict": "pass",
                        "summary": "Plan is clear and bounded.",
                        "must_fix": [],
                        "optional_improvements": ["Add timeout test"],
                        "unverified": ["Live network call"],
                    }
                ),
                encoding="utf-8",
            )
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

        with tempfile.TemporaryDirectory(prefix="ccc-ag-codex-") as data_dir:
            with (
                mock.patch.dict(os.environ, {"CCC_WAVE_DATA_DIR": data_dir}),
                mock.patch.object(cross_review, "_select_provider", return_value=("codex", "/usr/bin/codex")),
                mock.patch.object(cross_review.subprocess, "run", side_effect=fake_run),
            ):
                receipt = cross_review.wave_cross_review(
                    review_type="plan",
                    goal="Add MCP plugin",
                    subject="Step 1: write server",
                    provider="codex",
                    effort="high",
                )
                self.assertEqual(receipt["provider"], "codex")
                self.assertEqual(receipt["review"]["verdict"], "pass")


class TestMcpStdioProtocol(unittest.TestCase):
    def test_launcher_tools_resources_and_mcp_app_dashboard(self) -> None:
        requests = [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}},
            },
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            {"jsonrpc": "2.0", "id": 3, "method": "resources/list", "params": {}},
            {"jsonrpc": "2.0", "id": 4, "method": "resources/read", "params": {"uri": DASHBOARD_URI}},
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "wave_dashboard", "arguments": {}}},
        ]
        stdin_text = "\n".join(json.dumps(r) for r in requests) + "\n"
        launcher = PLUGIN_DIR / "bin" / "ccc-wave-mcp"
        with tempfile.TemporaryDirectory(prefix="ccc-ag-mcp-data-") as data_dir:
            env = dict(os.environ, CCC_WAVE_DATA_DIR=data_dir)
            proc = subprocess.run(
                [str(launcher)],
                input=stdin_text,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=15,
                check=True,
            )
        lines = [json.loads(line) for line in proc.stdout.strip().splitlines()]
        self.assertEqual(len(lines), 5)

        tools = {t["name"]: t for t in lines[1]["result"]["tools"]}
        expected_tools = {
            "wave_doctor",
            "wave_scan",
            "wave_tools_inspect",
            "wave_tools_verify",
            "wave_tools_install",
            "wave_query",
            "wave_preview_map",
            "wave_preview_context",
            "wave_preview_symbol",
            "wave_preview_graph",
            "wave_agent_skills",
            "wave_run_checks",
            "wave_commit_subject",
            "wave_resolve_docs",
            "wave_public_search",
            "wave_research_merge",
            "wave_cross_review",
            "wave_list_reviews",
            "wave_get_review",
            "wave_dashboard",
            "wave_app_get_dashboard_state",
        }
        self.assertEqual(set(tools.keys()), expected_tools)
        self.assertEqual(tools["wave_dashboard"]["_meta"]["ui"]["resourceUri"], DASHBOARD_URI)
        self.assertEqual(tools["wave_app_get_dashboard_state"]["_meta"]["ui"]["visibility"], ["app"])

        resources = lines[2]["result"]["resources"]
        self.assertEqual(resources[0]["uri"], DASHBOARD_URI)
        self.assertEqual(resources[0]["mimeType"], "text/html;profile=mcp-app")

        html_content = lines[3]["result"]["contents"][0]["text"]
        self.assertIn("<!doctype html>", html_content.lower())
        self.assertIn("CCC Wave", html_content)

        dash_res = lines[4]["result"]
        self.assertFalse(dash_res["isError"])
        self.assertIn("doctor", dash_res["structuredContent"])


if __name__ == "__main__":
    unittest.main()
