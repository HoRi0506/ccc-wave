"""Adapter layer for importing upstream ccc-wave Python modules directly."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Any


def resolve_wave_root() -> Path:
    """Locate the upstream ccc-wave/wave directory without modifying upstream files."""
    candidates: list[Path] = []
    if env_root := os.environ.get("CCC_WAVE_REPO_ROOT"):
        candidates.append(Path(env_root) / "wave")
        candidates.append(Path(env_root))
    here = Path(__file__).resolve()
    # Repo layout: <repo>/antigravity-plugin/server/wave_bridge.py
    candidates.append(here.parents[2] / "wave")
    # Standalone copy layout: <plugin>/wave
    candidates.append(here.parents[1] / "wave")

    for candidate in candidates:
        if (candidate / "controller.py").is_file():
            return candidate.resolve()
    raise RuntimeError(
        "Could not locate ccc-wave 'wave/' directory. "
        "Set CCC_WAVE_REPO_ROOT to your ccc-wave clone path."
    )


_WAVE_GUARDS_PATCHED = False


def ensure_wave_sys_path(wave_root: Path | None = None) -> Path:
    """Expose upstream flat module namespace (wave/ and its subdirs) on sys.path."""
    root = (wave_root or resolve_wave_root()).resolve()
    dirs = [root]
    for path in sorted(root.rglob("*")):
        if not path.is_dir():
            continue
        if path.name.startswith(".") or path.name == "__pycache__":
            continue
        if "skills" in path.relative_to(root).parts:
            continue
        dirs.append(path)
    for directory in reversed(dirs):
        text = str(directory)
        if text not in sys.path:
            sys.path.insert(0, text)
    _patch_upstream_runtime_guards(root)
    return root


def _patch_upstream_runtime_guards(wave_root: Path) -> None:
    """Apply non-invasive runtime guards so upstream wave/ runs cleanly without editing it."""
    global _WAVE_GUARDS_PATCHED
    if _WAVE_GUARDS_PATCHED:
        return

    try:
        import tool_paths

        def _safe_paths(root: Path) -> list[str]:
            managed = [tool_paths.BASE / name / "node_modules/.bin" for name in tool_paths.NPM]
            managed.append(tool_paths.BASE / "ruff/bin")
            defaults = [Path("/opt/homebrew/bin"), Path("/usr/local/bin"), Path.home() / ".cargo/bin"]
            configured = [Path(item) for item in os.get_exec_path()]
            extra: list[Path] = []
            for prefix in ("/opt/homebrew", "/usr/local"):
                extra.extend(Path(prefix) / "opt" / package / "bin" for package in ("openjdk@25", "llvm"))
            java = [Path(os.environ["JAVA_HOME"]) / "bin"] if os.environ.get("JAVA_HOME") else []
            system = [path for path in configured if path == Path("/usr/bin")]
            local = [path for path in configured if path not in system]
            result: list[str] = []
            for directory in managed + java + local + defaults + extra + system:
                try:
                    if directory.is_absolute() and directory.is_dir() and not directory.resolve().is_relative_to(root):
                        result.append(str(directory))
                except OSError:
                    continue
            return list(dict.fromkeys(result))

        def _safe_pytest_python() -> str | None:
            try:
                python = tool_paths.BASE / "pytest/bin/python3"
                if python.is_file() and (python.parent / "pytest").is_file():
                    return str(python)
            except OSError:
                return None
            return None

        tool_paths.paths = _safe_paths
        tool_paths.pytest_python = _safe_pytest_python
    except Exception:
        pass

    try:
        import agent_skills

        agents_dir = wave_root / "skills" / "agents"
        if agents_dir.is_dir():
            agent_skills.ROOT = agents_dir
    except Exception:
        pass

    _WAVE_GUARDS_PATCHED = True


def canonical_project_root(project_root: str) -> Path:
    root = Path(project_root).expanduser().resolve(strict=True)
    if not root.is_dir() or root == root.parent or root == Path.home().resolve():
        raise ValueError("project_root must be a specific project directory (not / or $HOME)")
    return root


def _probe_cli(name: str, env_override: str) -> dict[str, Any]:
    explicit = os.environ.get(env_override)
    executable: str | None = None
    if explicit:
        path = Path(explicit).expanduser()
        if path.is_absolute() and path.is_file() and os.access(path, os.X_OK):
            executable = str(path.resolve())
        else:
            return {"available": False, "path": explicit, "error": f"{env_override} is not an executable absolute path"}
    else:
        search_path = os.environ.get("PATH", "")
        extra_dirs = [
            str(Path.home() / ".local" / "bin"),
            "/opt/homebrew/bin",
            "/usr/local/bin",
        ]
        merged = os.pathsep.join([p for p in [search_path, *extra_dirs] if p])
        found = shutil.which(name, path=merged)
        if found:
            executable = str(Path(found).resolve())

    if not executable:
        return {"available": False, "path": None, "error": f"{name} CLI not found on PATH"}

    try:
        proc = subprocess.run(
            [executable, "--version"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=5,
            check=False,
        )
        version = (proc.stdout or proc.stderr).strip().splitlines()[0] if (proc.stdout or proc.stderr).strip() else ""
        return {
            "available": proc.returncode == 0,
            "path": executable,
            "version": version,
            "exit_code": proc.returncode,
        }
    except (OSError, subprocess.SubprocessError) as exc:
        return {"available": False, "path": executable, "error": str(exc)}


def wave_doctor(project_root: str | None = None) -> dict[str, Any]:
    wave_root = ensure_wave_sys_path()
    result: dict[str, Any] = {
        "wave_root": str(wave_root),
        "python": {
            "executable": sys.executable,
            "version": sys.version.split()[0],
        },
        "providers": {
            "claude": _probe_cli("claude", "CCC_CLAUDE_BIN"),
            "codex": _probe_cli("codex", "CCC_CODEX_BIN"),
        },
    }
    if project_root:
        result["project_scan"] = wave_scan(project_root)
    return result


def wave_scan(project_root: str) -> dict[str, Any]:
    ensure_wave_sys_path()
    import language

    root = canonical_project_root(project_root)
    data = language.scan(root)
    data["project_root"] = str(root)
    return data


def wave_tools_inspect(
    project_root: str,
    selected_tools: list[str] | None = None,
    project_env_only: bool = False,
) -> dict[str, Any]:
    ensure_wave_sys_path()
    import tool_setup

    root = canonical_project_root(project_root)
    if project_env_only:
        import project_environment

        return project_environment.preview(root)
    return tool_setup.describe(root, tuple(selected_tools or ()))


def wave_tools_verify(
    project_root: str,
    tools: list[str] | None = None,
) -> dict[str, Any]:
    ensure_wave_sys_path()
    import tool_setup

    root = canonical_project_root(project_root)
    return tool_setup.verify(root, list(tools or []))


def wave_tools_install(
    project_root: str,
    approval: str,
    selected_tools: list[str] | None = None,
    project_env: bool = False,
) -> dict[str, Any]:
    ensure_wave_sys_path()
    import tool_setup

    root = canonical_project_root(project_root)
    if project_env:
        import project_environment

        return project_environment.install(root, approval)
    if not selected_tools:
        raise ValueError("selected_tools is required unless project_env=true")
    return tool_setup.apply(root, list(selected_tools), approval)


def wave_query(
    project_root: str,
    file: str,
    operation: str,
    line: int,
    column: int,
) -> dict[str, Any]:
    ensure_wave_sys_path()
    import language

    root = canonical_project_root(project_root)
    return language.query(root, file, operation, int(line), int(column))


def wave_preview_map(
    project_root: str,
    budget_bytes: int,
    required_files: list[str],
    candidate_files: list[str] | None = None,
) -> dict[str, Any]:
    ensure_wave_sys_path()
    import repo_map

    root = canonical_project_root(project_root)
    args = [str(root), str(int(budget_bytes)), *required_files, "--", *(candidate_files or [])]
    return repo_map.command(args)


def wave_preview_context(
    project_root: str,
    required_files: list[str],
    candidate_files: list[str] | None = None,
) -> dict[str, Any]:
    ensure_wave_sys_path()
    import context_preview

    root = canonical_project_root(project_root)
    return context_preview.preview(str(root), list(required_files), list(candidate_files or []))


def wave_preview_symbol(
    project_root: str,
    file: str,
    line: int,
    column: int,
    candidate_files: list[str],
) -> dict[str, Any]:
    ensure_wave_sys_path()
    import symbol_preview

    root = canonical_project_root(project_root)
    args = [str(root), file, str(int(line)), str(int(column)), "--", *candidate_files]
    return symbol_preview.command(args)


def wave_preview_graph(tasks: list[dict[str, Any]]) -> dict[str, Any]:
    ensure_wave_sys_path()
    import graph_preview

    return graph_preview.preview(tasks)


def wave_agent_skills(
    task_kind: str | None = None,
    files: list[str] | None = None,
    context: list[str] | None = None,
    include_guidance: bool = True,
) -> dict[str, Any]:
    ensure_wave_sys_path()
    import agent_skills
    import skill_match
    import skill_signals

    cards = agent_skills.catalog()
    catalog_summary = {
        name: {"description": desc, "triggers": list(triggers)}
        for name, (desc, triggers) in cards.items()
    }
    result: dict[str, Any] = {
        "count": len(catalog_summary),
        "catalog": catalog_summary,
        "model_calls": 0,
    }
    if task_kind is not None:
        inferred_signals = skill_signals.signals(task_kind, list(files or []), list(context or []))
        recommended = skill_match.match({k: v[1] for k, v in cards.items()}, inferred_signals)[:3]
        result["signals"] = inferred_signals
        result["recommended"] = recommended
        if include_guidance:
            result["guidance"] = {key: agent_skills.read_card(key, body=True) for key in recommended}
    return result


def wave_run_checks(
    project_root: str,
    files: list[str],
    overrides: dict[str, str] | None = None,
) -> dict[str, Any]:
    ensure_wave_sys_path()
    import checks

    root = canonical_project_root(project_root)
    return checks.run(str(root), list(files), overrides=overrides)


def wave_commit_subject(
    action: str,
    commit_type: str | None = None,
    summary: str | None = None,
    subject: str | None = None,
) -> dict[str, Any]:
    ensure_wave_sys_path()
    import commit_subject as cs

    if action == "compose":
        if not commit_type or not summary:
            raise ValueError("compose requires both commit_type and summary")
        composed = cs.compose(commit_type, summary)
        return {"subject": composed, "model_calls": 0}
    if action == "validate":
        if not subject:
            raise ValueError("validate requires subject")
        validated = cs.validate(subject)
        return {"subject": validated, "valid": True, "model_calls": 0}
    raise ValueError("action must be 'compose' or 'validate'")


def wave_resolve_docs(repo: str) -> dict[str, Any]:
    ensure_wave_sys_path()
    import github_docs
    import public_search

    return github_docs.resolve(repo, public_search._read)


def wave_public_search(
    catalog: str,
    queries: list[str],
    choice: int = 1,
    repo: str | None = None,
    commit: str | None = None,
    paths: list[str] | None = None,
) -> dict[str, Any]:
    ensure_wave_sys_path()
    import public_search

    spec: dict[str, Any] = {"catalog": catalog, "queries": list(queries)}
    if catalog == "github-docs":
        if not repo or not commit or not paths:
            raise ValueError("github-docs catalog requires repo, commit (40-char SHA), and paths")
        spec.update(repo=repo, commit=commit, paths=list(paths))
    sources = public_search.search(spec, {"choice": int(choice)})
    return {
        "catalog": catalog,
        "phrase": queries[int(choice) - 1],
        "count": len(sources),
        "sources": sources,
        "model_calls": 0,
    }


def wave_research_merge(level: str, results: list[dict[str, Any]]) -> dict[str, Any]:
    ensure_wave_sys_path()
    import research

    return research.merge(level, results)


def read_evidence_files(
    project_root: str,
    files: list[str],
    max_file_bytes: int = 65536,
    max_total_bytes: int = 262144,
) -> dict[str, dict[str, Any]]:
    """Read bounded, validated project files with SHA-256 hashes for review evidence."""
    root = canonical_project_root(project_root)
    remaining = max_total_bytes
    evidence: dict[str, dict[str, Any]] = {}
    for rel_str in files:
        rel = Path(rel_str)
        if rel.is_absolute() or ".." in rel.parts:
            raise ValueError(f"Invalid relative file path: {rel_str}")
        target = (root / rel).resolve(strict=True)
        if not target.is_relative_to(root) or not target.is_file():
            raise ValueError(f"File outside project or not a regular file: {rel_str}")
        raw = target.read_bytes()
        if len(raw) > max_file_bytes or len(raw) > remaining:
            raise ValueError(
                f"Evidence file exceeds byte budget ({rel_str}: {len(raw)} bytes, remaining: {remaining})"
            )
        remaining -= len(raw)
        evidence[rel.as_posix()] = {
            "sha256": hashlib.sha256(raw).hexdigest(),
            "bytes": len(raw),
            "content": raw.decode("utf-8", errors="replace"),
        }
    return evidence
