#!/usr/bin/env python3
"""CCC Wave MCP server entry point for Antigravity."""
from __future__ import annotations

import os
from pathlib import Path
import sys

SERVER_DIR = Path(__file__).resolve().parent
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

from cross_review import (
    wave_cross_review,
    wave_dashboard_state,
    wave_get_review,
    wave_list_reviews,
)
from mcp_stdio import McpStdioServer, ResourceDef, ToolDef
from wave_bridge import (
    wave_agent_skills,
    wave_commit_subject,
    wave_doctor,
    wave_preview_context,
    wave_preview_graph,
    wave_preview_map,
    wave_preview_symbol,
    wave_public_search,
    wave_query,
    wave_research_merge,
    wave_resolve_docs,
    wave_run_checks,
    wave_scan,
    wave_tools_inspect,
    wave_tools_install,
    wave_tools_verify,
)

DASHBOARD_URI = "ui://ccc-wave/dashboard.html"
DASHBOARD_META = {
    "ui": {"resourceUri": DASHBOARD_URI},
    "com.google.antigravity/ui": {
        "entrypoints": [
            {"type": "aux_pane", "title": "CCC Wave"},
            {"type": "global", "title": "CCC Wave"},
        ]
    },
}
APP_ONLY_META = {"ui": {"visibility": ["app"]}}


def _read_dashboard_html() -> str:
    override = os.environ.get("CCC_WAVE_DASHBOARD_HTML")
    path = Path(override) if override else SERVER_DIR / "dashboard.html"
    if not path.is_file():
        raise FileNotFoundError(f"Dashboard HTML bundle missing: {path}")
    return path.read_text(encoding="utf-8")


def build_server() -> McpStdioServer:
    server = McpStdioServer(name="ccc-wave-antigravity", version="0.2.0")

    server.add_resource(
        ResourceDef(
            uri=DASHBOARD_URI,
            name="CCC Wave Review Dashboard",
            description="Interactive side-pane dashboard for CCC Wave cross-vendor reviews and checks.",
            mime_type="text/html;profile=mcp-app",
            meta={"ui": {"prefersBorder": False}},
            reader=_read_dashboard_html,
        )
    )

    # --- 1. Environment & Project Tooling ---
    server.add_tool(
        ToolDef(
            name="wave_doctor",
            title="Check CCC Wave environment",
            description=(
                "Verify upstream ccc-wave Python modules, Python runtime, and installed external "
                "reviewer CLIs (claude, codex). Optionally scan a project root."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "project_root": {
                        "type": "string",
                        "description": "Optional absolute path to a project directory to scan.",
                    }
                },
                "additionalProperties": False,
            },
            handler=lambda args: wave_doctor(project_root=args.get("project_root")),
        )
    )

    server.add_tool(
        ToolDef(
            name="wave_scan",
            title="Scan project languages and test readiness",
            description=(
                "Offline inventory of a trusted project: languages, available LSP servers, "
                "build manifests, and test readiness signals using upstream ccc-wave."
            ),
            input_schema={
                "type": "object",
                "required": ["project_root"],
                "properties": {
                    "project_root": {
                        "type": "string",
                        "description": "Absolute path to the trusted project root.",
                    }
                },
                "additionalProperties": False,
            },
            handler=lambda args: wave_scan(args["project_root"]),
        )
    )

    server.add_tool(
        ToolDef(
            name="wave_tools_inspect",
            title="Inspect missing dev tools and preview install plan",
            description=(
                "Inspect required LSP servers, linters, and test runners for a project using "
                "ccc-wave's tool_setup. Optionally select tool IDs to preview exact install commands "
                "and generate a SHA-256 approval token (does not install anything)."
            ),
            input_schema={
                "type": "object",
                "required": ["project_root"],
                "properties": {
                    "project_root": {"type": "string"},
                    "selected_tools": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Optional tool IDs to preview install commands and get an approval hash.",
                    },
                    "project_env_only": {
                        "type": "boolean",
                        "default": False,
                        "description": "If true, inspect Python project_environment (.venv/pyright/pytest/ruff) plan.",
                    },
                },
                "additionalProperties": False,
            },
            handler=lambda args: wave_tools_inspect(
                args["project_root"],
                selected_tools=args.get("selected_tools"),
                project_env_only=bool(args.get("project_env_only", False)),
            ),
        )
    )

    server.add_tool(
        ToolDef(
            name="wave_tools_verify",
            title="Verify installed LSP and dev tools on isolated samples",
            description=(
                "Run ccc-wave verify-tools against temporary sample files to verify real LSP "
                "semantic responses and compiler/test runner availability."
            ),
            input_schema={
                "type": "object",
                "required": ["project_root"],
                "properties": {
                    "project_root": {"type": "string"},
                    "tools": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Optional subset of tool IDs to verify; defaults to all required project tools.",
                    },
                },
                "additionalProperties": False,
            },
            handler=lambda args: wave_tools_verify(args["project_root"], tools=args.get("tools")),
        )
    )

    server.add_tool(
        ToolDef(
            name="wave_tools_install",
            title="Install user-approved dev tools",
            description=(
                "Execute a user-approved tool install plan from wave_tools_inspect using its exact "
                "SHA-256 approval token. Only call after explicit user confirmation."
            ),
            input_schema={
                "type": "object",
                "required": ["project_root", "approval"],
                "properties": {
                    "project_root": {"type": "string"},
                    "approval": {
                        "type": "string",
                        "description": "Exact approval SHA-256 returned by wave_tools_inspect.",
                    },
                    "selected_tools": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Tool IDs matching the approved selection (required unless project_env=true).",
                    },
                    "project_env": {
                        "type": "boolean",
                        "default": False,
                        "description": "Set true to install the approved Python project_environment plan.",
                    },
                },
                "additionalProperties": False,
            },
            handler=lambda args: wave_tools_install(
                args["project_root"],
                args["approval"],
                selected_tools=args.get("selected_tools"),
                project_env=bool(args.get("project_env", False)),
            ),
        )
    )

    # --- 2. Semantic LSP Navigation & Budgeted Context Selection ---
    server.add_tool(
        ToolDef(
            name="wave_query",
            title="LSP symbol query",
            description=(
                "Query definition, hover, references, or document symbols at a 1-based line and "
                "UTF-16 column using the project's language server with ripgrep/text fallback."
            ),
            input_schema={
                "type": "object",
                "required": ["project_root", "file", "operation", "line", "column"],
                "properties": {
                    "project_root": {"type": "string", "description": "Absolute project directory."},
                    "file": {"type": "string", "description": "Relative source path inside project_root."},
                    "operation": {
                        "type": "string",
                        "enum": ["definition", "hover", "references", "symbols", "documentSymbol"],
                    },
                    "line": {"type": "integer", "minimum": 1, "description": "1-based line number."},
                    "column": {"type": "integer", "minimum": 1, "description": "1-based UTF-16 column."},
                },
                "additionalProperties": False,
            },
            handler=lambda args: wave_query(
                args["project_root"],
                args["file"],
                args["operation"],
                args["line"],
                args["column"],
            ),
        )
    )

    server.add_tool(
        ToolDef(
            name="wave_preview_map",
            title="Budgeted repo dependency map",
            description=(
                "Build a bounded local lexical dependency map and rank candidate files under a "
                "byte budget (zero model calls)."
            ),
            input_schema={
                "type": "object",
                "required": ["project_root", "budget_bytes", "required_files"],
                "properties": {
                    "project_root": {"type": "string"},
                    "budget_bytes": {"type": "integer", "minimum": 0, "maximum": 2097152},
                    "required_files": {"type": "array", "items": {"type": "string"}, "minItems": 1},
                    "candidate_files": {"type": "array", "items": {"type": "string"}},
                },
                "additionalProperties": False,
            },
            handler=lambda args: wave_preview_map(
                args["project_root"],
                args["budget_bytes"],
                args["required_files"],
                args.get("candidate_files"),
            ),
        )
    )

    server.add_tool(
        ToolDef(
            name="wave_preview_context",
            title="Python import reachability preview",
            description=(
                "Compute direct and transitive import reachability for flat Python modules "
                "before editing or sending context (zero model calls)."
            ),
            input_schema={
                "type": "object",
                "required": ["project_root", "required_files"],
                "properties": {
                    "project_root": {"type": "string"},
                    "required_files": {"type": "array", "items": {"type": "string"}, "minItems": 1},
                    "candidate_files": {"type": "array", "items": {"type": "string"}},
                },
                "additionalProperties": False,
            },
            handler=lambda args: wave_preview_context(
                args["project_root"],
                args["required_files"],
                args.get("candidate_files"),
            ),
        )
    )

    server.add_tool(
        ToolDef(
            name="wave_preview_symbol",
            title="Classify symbol references across candidates",
            description=(
                "Use LSP references + lexical fallback to classify candidate files into semantic, "
                "additional, and review_before_omitting sets."
            ),
            input_schema={
                "type": "object",
                "required": ["project_root", "file", "line", "column", "candidate_files"],
                "properties": {
                    "project_root": {"type": "string"},
                    "file": {"type": "string"},
                    "line": {"type": "integer", "minimum": 1},
                    "column": {"type": "integer", "minimum": 1},
                    "candidate_files": {"type": "array", "items": {"type": "string"}, "minItems": 1},
                },
                "additionalProperties": False,
            },
            handler=lambda args: wave_preview_symbol(
                args["project_root"],
                args["file"],
                args["line"],
                args["column"],
                args["candidate_files"],
            ),
        )
    )

    # --- 3. Planning DAG & Specialized Guidance ---
    server.add_tool(
        ToolDef(
            name="wave_preview_graph",
            title="Simulate task dependency DAG",
            description=(
                "Validate a 1..8 task dependency graph for cycles, compute parallel execution "
                "levels, and preview predecessor handoffs (zero model calls)."
            ),
            input_schema={
                "type": "object",
                "required": ["tasks"],
                "properties": {
                    "tasks": {
                        "type": "array",
                        "minItems": 1,
                        "maxItems": 8,
                        "items": {
                            "type": "object",
                            "required": ["id"],
                            "properties": {
                                "id": {"type": "string"},
                                "depends_on": {"type": "array", "items": {"type": "string"}},
                            },
                            "additionalProperties": False,
                        },
                    }
                },
                "additionalProperties": False,
            },
            handler=lambda args: wave_preview_graph(args["tasks"]),
        )
    )

    server.add_tool(
        ToolDef(
            name="wave_agent_skills",
            title="List or match CCC Wave specialized engineering cards",
            description=(
                "List ccc-wave's 8 built-in engineering guidance cards (implementation, "
                "systematic-debugging, test-design, verification-evidence, lsp-navigation, etc.) "
                "and optionally auto-match up to 3 cards for a given task_kind and file list."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "task_kind": {
                        "type": "string",
                        "enum": ["implement", "repair", "tests"],
                        "description": "Optional task kind to trigger automatic card matching.",
                    },
                    "files": {"type": "array", "items": {"type": "string"}},
                    "context": {"type": "array", "items": {"type": "string"}},
                    "include_guidance": {"type": "boolean", "default": True},
                },
                "additionalProperties": False,
            },
            handler=lambda args: wave_agent_skills(
                task_kind=args.get("task_kind"),
                files=args.get("files"),
                context=args.get("context"),
                include_guidance=bool(args.get("include_guidance", True)),
            ),
        )
    )

    # --- 4. Isolated Offline Checks & Commit Validation ---
    server.add_tool(
        ToolDef(
            name="wave_run_checks",
            title="Run isolated offline checks in a scratch copy",
            description=(
                "Stage a clean temporary copy of a trusted project (excluding secrets/build dirs), "
                "optionally apply candidate file overrides without mutating the real workspace, "
                "and run offline static checks and tests."
            ),
            input_schema={
                "type": "object",
                "required": ["project_root", "files"],
                "properties": {
                    "project_root": {"type": "string"},
                    "files": {"type": "array", "items": {"type": "string"}, "minItems": 1},
                    "overrides": {
                        "type": "object",
                        "additionalProperties": {"type": "string"},
                        "description": "Optional map of relative path -> proposed full file content.",
                    },
                },
                "additionalProperties": False,
            },
            handler=lambda args: wave_run_checks(
                args["project_root"],
                args["files"],
                overrides=args.get("overrides"),
            ),
        )
    )

    server.add_tool(
        ToolDef(
            name="wave_commit_subject",
            title="Compose or validate conventional commit subject",
            description="Compose or validate a commit subject using ccc-wave's zero-model-call checker.",
            input_schema={
                "type": "object",
                "required": ["action"],
                "properties": {
                    "action": {"type": "string", "enum": ["compose", "validate"]},
                    "commit_type": {"type": "string"},
                    "summary": {"type": "string"},
                    "subject": {"type": "string"},
                },
                "additionalProperties": False,
            },
            handler=lambda args: wave_commit_subject(
                args["action"],
                commit_type=args.get("commit_type"),
                summary=args.get("summary"),
                subject=args.get("subject"),
            ),
        )
    )

    # --- 5. Evidence-Pinned Research & Claim Conflict Analysis ---
    server.add_tool(
        ToolDef(
            name="wave_resolve_docs",
            title="Pin public GitHub repository commit SHA",
            description=(
                "Resolve the latest 40-char commit SHA of a public GitHub repository (owner/repo) "
                "for reproducible line-pinned documentation excerpts."
            ),
            input_schema={
                "type": "object",
                "required": ["repo"],
                "properties": {
                    "repo": {"type": "string", "description": "Public GitHub repo in 'owner/repo' format."}
                },
                "additionalProperties": False,
            },
            handler=lambda args: wave_resolve_docs(args["repo"]),
        )
    )

    server.add_tool(
        ToolDef(
            name="wave_public_search",
            title="Fetch pinned evidence from fixed public catalogs",
            description=(
                "Retrieve bounded, citation-pinned excerpts from fixed public catalogs: "
                "'github-docs' (commit + line-range pinned .md/.mdx/.rst), 'wiki-en'/'wiki-ko'/'wiki-ja' "
                "(revision-pinned leads), or 'crossref' (DOI paper metadata)."
            ),
            input_schema={
                "type": "object",
                "required": ["catalog", "queries"],
                "properties": {
                    "catalog": {
                        "type": "string",
                        "enum": ["github-docs", "wiki-en", "wiki-ko", "wiki-ja", "crossref"],
                    },
                    "queries": {
                        "type": "array",
                        "items": {"type": "string"},
                        "minItems": 1,
                        "maxItems": 4,
                    },
                    "choice": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 4,
                        "default": 1,
                        "description": "1-based index into queries to execute.",
                    },
                    "repo": {"type": "string", "description": "Required for github-docs ('owner/repo')."},
                    "commit": {"type": "string", "description": "Required for github-docs (40-char commit SHA)."},
                    "paths": {
                        "type": "array",
                        "items": {"type": "string"},
                        "minItems": 1,
                        "maxItems": 2,
                        "description": "Required for github-docs (1-2 .md/.mdx/.rst paths).",
                    },
                },
                "additionalProperties": False,
            },
            handler=lambda args: wave_public_search(
                args["catalog"],
                args["queries"],
                choice=int(args.get("choice", 1)),
                repo=args.get("repo"),
                commit=args.get("commit"),
                paths=args.get("paths"),
            ),
        )
    )

    server.add_tool(
        ToolDef(
            name="wave_research_merge",
            title="Merge claims and detect conflicts/incomparability",
            description=(
                "Validate and merge 1-2 structured research claim sets using ccc-wave's deterministic "
                "evidence checker: detects conflicts, duplicates, incomparable benchmark conditions "
                "(dataset/metric/input/hardware/precision/batch), repeated sources, and review_ids."
            ),
            input_schema={
                "type": "object",
                "required": ["level", "results"],
                "properties": {
                    "level": {"type": "string", "enum": ["light", "selective", "full"]},
                    "results": {
                        "type": "array",
                        "minItems": 1,
                        "maxItems": 2,
                        "items": {
                            "type": "object",
                            "required": ["question", "claims", "limitations"],
                            "properties": {
                                "question": {"type": "string"},
                                "limitations": {"type": "array", "items": {"type": "string"}},
                                "claims": {"type": "array", "items": {"type": "object"}},
                            },
                            "additionalProperties": False,
                        },
                    },
                },
                "additionalProperties": False,
            },
            handler=lambda args: wave_research_merge(args["level"], args["results"]),
        )
    )

    # --- 6. Cross-Vendor Review Gate & Interactive MCP App Dashboard ---
    server.add_tool(
        ToolDef(
            name="wave_cross_review",
            title="Cross-vendor review gate (Claude / Codex)",
            description=(
                "Send a plan or code candidate from Antigravity to an independent external reviewer "
                "(Claude Code or Codex CLI) using CCC Wave's adversarial review contract. "
                "Optionally runs isolated offline checks first and attaches the test report. "
                "Saves a structured review receipt and returns pass/revise with must_fix findings."
            ),
            input_schema={
                "type": "object",
                "required": ["review_type", "goal", "subject"],
                "properties": {
                    "review_type": {
                        "type": "string",
                        "enum": ["plan", "code"],
                        "description": "'plan' for pre-execution plan review; 'code' for diff/candidate review.",
                    },
                    "goal": {
                        "type": "string",
                        "description": "Task goal, acceptance criteria, and scope boundaries.",
                    },
                    "subject": {
                        "type": "string",
                        "description": "The plan, diff, or summary to be independently challenged.",
                    },
                    "provider": {
                        "type": "string",
                        "enum": ["auto", "claude", "codex"],
                        "default": "auto",
                        "description": "External reviewer CLI. 'auto' picks claude if available, else codex.",
                    },
                    "project_root": {
                        "type": "string",
                        "description": "Optional absolute project directory for evidence files or isolated checks.",
                    },
                    "files": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Optional relative file paths to attach with SHA-256 hashes.",
                    },
                    "overrides": {
                        "type": "object",
                        "additionalProperties": {"type": "string"},
                        "description": "Optional proposed file contents (relative path -> full text).",
                    },
                    "run_isolated_checks": {
                        "type": "boolean",
                        "default": False,
                        "description": "If true, runs wave_run_checks on a scratch copy before calling the reviewer.",
                    },
                    "model": {"type": "string", "description": "Optional model override for the reviewer CLI."},
                    "effort": {
                        "type": "string",
                        "enum": ["low", "medium", "high", "xhigh"],
                        "description": "Optional reasoning effort level.",
                    },
                    "timeout_seconds": {
                        "type": "integer",
                        "minimum": 30,
                        "maximum": 600,
                        "default": 180,
                    },
                    "dry_run": {
                        "type": "boolean",
                        "default": False,
                        "description": "If true, build prompt and optional checks without invoking the external CLI.",
                    },
                },
                "additionalProperties": False,
            },
            handler=lambda args: wave_cross_review(
                review_type=args["review_type"],
                goal=args["goal"],
                subject=args["subject"],
                provider=args.get("provider", "auto"),
                project_root=args.get("project_root"),
                files=args.get("files"),
                overrides=args.get("overrides"),
                run_isolated_checks=bool(args.get("run_isolated_checks", False)),
                model=args.get("model"),
                effort=args.get("effort"),
                timeout_seconds=int(args.get("timeout_seconds", 180)),
                dry_run=bool(args.get("dry_run", False)),
            ),
        )
    )

    server.add_tool(
        ToolDef(
            name="wave_list_reviews",
            title="List recent cross-review receipts",
            description="List saved cross-review receipts (verdict, provider, must_fix counts, paths).",
            input_schema={
                "type": "object",
                "properties": {
                    "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 10}
                },
                "additionalProperties": False,
            },
            handler=lambda args: wave_list_reviews(limit=int(args.get("limit", 10))),
        )
    )

    server.add_tool(
        ToolDef(
            name="wave_get_review",
            title="Get full cross-review receipt details",
            description="Read the complete saved JSON receipt for a specific review_id.",
            input_schema={
                "type": "object",
                "required": ["review_id"],
                "properties": {
                    "review_id": {"type": "string"},
                },
                "additionalProperties": False,
            },
            handler=lambda args: wave_get_review(args["review_id"]),
        )
    )

    server.add_tool(
        ToolDef(
            name="wave_dashboard",
            title="Open CCC Wave Review Dashboard",
            description=(
                "Open the interactive CCC Wave side-pane dashboard showing provider readiness, "
                "cross-vendor review history, pass/revise verdicts, must_fix findings, and "
                "isolated check reports."
            ),
            meta=DASHBOARD_META,
            input_schema={
                "type": "object",
                "properties": {
                    "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 20},
                    "selected_review_id": {"type": "string"},
                },
                "additionalProperties": False,
            },
            handler=lambda args: wave_dashboard_state(
                limit=int(args.get("limit", 20)),
                selected_review_id=args.get("selected_review_id"),
            ),
        )
    )

    server.add_tool(
        ToolDef(
            name="wave_app_get_dashboard_state",
            title="Refresh dashboard state (app-only)",
            description="Internal app-only tool to refresh dashboard data and load a selected review.",
            meta=APP_ONLY_META,
            input_schema={
                "type": "object",
                "properties": {
                    "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 20},
                    "selected_review_id": {"type": "string"},
                },
                "additionalProperties": False,
            },
            handler=lambda args: wave_dashboard_state(
                limit=int(args.get("limit", 20)),
                selected_review_id=args.get("selected_review_id"),
            ),
        )
    )

    return server


def main() -> int:
    return build_server().serve_forever()


if __name__ == "__main__":
    raise SystemExit(main())
