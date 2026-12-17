# CCC Wave Plugin Guardrails

Follow these boundaries whenever using the `ccc-wave` MCP server (`ccc-wave_wave`):

- **Use Antigravity as host orchestrator**: Do not invoke Codex-specific `$ccc` or `$csetup` shell workflows. Use the structured `wave_*` MCP tools directly.
- **Require explicit user approval for tool installs**: Before calling `wave_tools_install`, always run `wave_tools_inspect`, present the exact commands/scope to the user, and wait for explicit confirmation.
- **Protect secrets on cross-vendor review**: Never pass API keys, `.env` files, private credentials, or unrelated sensitive files into `wave_cross_review` (`subject`, `files`, or `overrides`). Remind the user when code will be sent to an external reviewer (`claude` or `codex`) if they have not already asked for cross-review.
- **Verify scope before scanning or checking**: Pass a specific project directory as `project_root` (never `/` or `$HOME`).
- **Respect review invariants**: Treat `verdict: "revise"` with `must_fix` items as a genuine gate—verify each finding against the codebase and resolve or explicitly explain any disagreement before finalizing changes.
- **Prefer isolated checks before risky edits**: When validating non-trivial edits, use `wave_run_checks` with `overrides` (or `wave_cross_review` with `run_isolated_checks: true`) to test in a scratch copy before mutating the real workspace.
- **Keep benchmark comparisons honest**: When comparing metrics across sources with `wave_research_merge`, never rank entries flagged as `incomparable`.
