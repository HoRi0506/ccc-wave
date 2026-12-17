---
name: ccc-wave-antigravity
description: >-
  Use CCC Wave's full non-redundant local MCP toolkit in Antigravity: project tool
  inspection/verification/approval-bound install, LSP symbol navigation, budgeted
  context packing, task DAG simulation, engineering guidance cards, isolated
  scratch-copy checks, evidence-pinned public research and claim conflict merging,
  cross-vendor review with Claude Code or Codex CLI, and the side-pane Review Dashboard.
---

# CCC Wave for Antigravity

This skill coordinates Antigravity (as primary host orchestrator) with the `ccc-wave_wave` MCP server. All Codex-specific shell workflows (`$ccc`, `$csetup`, fixed dual-worker pool) are intentionally excluded in favor of Antigravity's native orchestration; every non-redundant CCC Wave capability is exposed as a structured MCP tool below.

## Tool Catalog

### 1. Environment & Project Tooling
- `wave_doctor`: Check `wave/` root, Python runtime, `claude`/`codex` CLI availability, and optional project scan.
- `wave_scan`: Offline inventory of languages, installed LSP servers, build files, and `test_readiness`.
- `wave_tools_inspect`: Detect missing LSP servers/linters/test tools (or Python `project_environment`) and preview exact install commands + a SHA-256 `approval` hash.
- `wave_tools_verify`: Verify installed LSP servers and dev tools on isolated sample files.
- `wave_tools_install`: Execute an approved install plan using the exact `approval` SHA-256 **only after explicit user confirmation**.

### 2. LSP Navigation & Budgeted Context Packing
- `wave_query`: Semantic `definition`, `hover`, `references`, `symbols`, or `documentSymbol` at 1-based line and UTF-16 column (with `rg`/text fallback).
- `wave_preview_map`: Byte-budgeted lexical dependency map and ranked file selection with SHA-256 hashes.
- `wave_preview_context`: Direct & transitive import reachability for flat Python folders.
- `wave_preview_symbol`: Classify candidate files into `semantic`, `additional`, and `review_before_omitting`.

### 3. Task DAG & Specialized Engineering Cards
- `wave_preview_graph`: Validate 1–8 tasks for dependency cycles, parallel levels, and predecessor handoffs.
- `wave_agent_skills`: Inspect CCC Wave's 8 engineering cards and auto-match up to 3 cards for `task_kind` (`implement`/`repair`/`tests`) + files.

### 4. Isolated Offline Checks & Commit Formatting
- `wave_run_checks`: Stage a clean copy (excluding secrets/build dirs), optionally apply `overrides`, and run offline static checks and unit tests without mutating the real workspace.
- `wave_commit_subject`: Compose or validate conventional commit subjects (zero model calls).

### 5. Evidence-Pinned Research & Claim Conflict Merging
- `wave_resolve_docs`: Pin the latest 40-char commit SHA of a public GitHub repo (`owner/repo`).
- `wave_public_search`: Fetch citation-pinned excerpts from fixed catalogs (`github-docs` with commit + line numbers, `wiki-en`/`wiki-ko`/`wiki-ja` with revision IDs, or `crossref` DOI metadata).
- `wave_research_merge`: Validate and merge 1–2 structured claim sets to deterministically flag `conflicts`, `duplicates`, benchmark `incomparable` conditions (`dataset`/`metric`/`input`/`hardware`/`precision`/`batch`), `repeated_sources`, and `review_ids`.

### 6. Cross-Vendor Review Gate & Interactive Side-Pane Dashboard
- `wave_cross_review`: Send Antigravity's `plan` or `code` candidate to `claude` or `codex` (read-only, zero tools, schema-enforced JSON), optionally attaching `wave_run_checks` results, and save a structured receipt.
- `wave_list_reviews` / `wave_get_review`: List or inspect saved cross-review receipts.
- `wave_dashboard`: Open the interactive MCP App dashboard in Antigravity's side pane (`aux_pane`) or sidebar (`global`) to view review flows, `must_fix` findings, check results, and send fix requests back into the conversation.

## Guardrails

- **Never pass secrets** (`.env`, API keys, credentials) into `wave_cross_review`.
- **Always confirm with the user** before calling `wave_tools_install` (show the exact commands and scope from `wave_tools_inspect` first).
- **Never pass `/` or `$HOME`** as `project_root`.
- **Treat `verdict: "revise"` as a real gate**: inspect every `must_fix` against actual code evidence before applying or finalizing changes.
