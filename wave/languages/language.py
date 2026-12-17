"""Offline inventory and optional semantic navigation for trusted local projects."""
import argparse
import json
import os
import re
import subprocess
import sys
from itertools import chain
from pathlib import Path

import lsp_client
from tool_paths import paths

PROFILES = {
    "python": ("py pyi", ["pyright-langserver", "--stdio"]),
    "c": ("c h", ["clangd", "--background-index=false"]),
    "cpp": ("cpp cc cxx hpp hh hxx", ["clangd", "--background-index=false"]),
    "java": ("java", ["jdtls"]),
    "javascript": ("js cjs mjs jsx", ["typescript-language-server", "--stdio"]),
    "typescript": ("ts tsx mts cts", ["typescript-language-server", "--stdio"]),
    "rust": ("rs", ["rust-analyzer"]),
    "go": ("go", ["gopls"]),
}
EXT = {"." + ext: key for key, (exts, _) in PROFILES.items() for ext in exts.split()}
BUILD = set(("Cargo.toml CMakeLists.txt Makefile pom.xml build.gradle build.gradle.kts "
             "package.json tsconfig.json go.mod pytest.ini ruff.toml setup.cfg tox.ini pyproject.toml setup.py requirements.txt "
             "compile_commands.json").split())
IGNORE = set(("build dist target vendor out node_modules venv env __pycache__ coverage "
              "generated third_party bin obj DerivedData").split())
OPS = ("definition", "hover", "references", "symbols", "documentSymbol")

_NATIVE_CALL = None


def _native(name, *args):
    """Return an exact int from the optional native bridge, else None."""
    global _NATIVE_CALL
    if _NATIVE_CALL is None:
        try:
            from native_metrics import call
        except Exception:
            call = False
        _NATIVE_CALL = call
    if not _NATIVE_CALL:
        return None
    try:
        result = _NATIVE_CALL(name, *args)
    except Exception:
        return None
    return result if type(result) is int else None


def environment(root):
    entries = paths(root)
    return {**os.environ, "PATH": os.pathsep.join(entries)}


def tool(root, env, name):
    for entry in env["PATH"].split(os.pathsep):
        if not entry:
            continue
        path = Path(entry) / name
        if path.is_file() and os.access(path, os.X_OK) and not path.resolve().is_relative_to(root):
            return str(path)
    return None


def _native_allowed(part):
    flags = (int(part.startswith(".")), int(part in IGNORE),
             int(part.startswith("cmake-build-")))
    result = _native("ccc_file", *flags)
    if result in (0, 1):
        return result == 1
    return None


def allowed(part):
    if type(part) is str:
        result = _native_allowed(part)
        if result is not None:
            return result
    return not part.startswith(".") and part not in IGNORE and not part.startswith("cmake-build-")


def files(root):
    for folder, dirs, names in os.walk(root):
        base = Path(folder)
        dirs[:] = sorted(d for d in dirs if allowed(d) and not (base/d).is_symlink())
        for name in sorted(names):
            path = base/name
            if allowed(name) and (name in BUILD or path.suffix in EXT):
                if not path.is_symlink() and path.is_file():
                    yield path


def scan(root):
    env = environment(root)
    from check_readiness import inventory, GROUPS
    languages, manifests = {}, []
    groups = set()
    python_hint = False
    for path in files(root):
        if path.name in BUILD:
            if len(manifests) < 100:
                manifests.append(str(path.relative_to(root)))
        elif path.suffix in EXT:
            groups.update(k for k, values in GROUPS.items() if path.suffix in values)
            if path.suffix == '.py' and (path.name.startswith('test') or path.name.endswith('_test.py')):
                python_hint = True
            key = EXT[path.suffix]
            if key not in languages:
                name = PROFILES[key][1][0]
                languages[key] = {"server": name if tool(root, env, name) else None, "files": 0}
            languages[key]["files"] += 1
    return {"languages": languages, "build_files": manifests,
            "test_readiness": inventory(root, groups, python_hint)}


def position(text, line, col):
    rows = text.split("\n")
    if line < 1 or line > len(rows) or col < 1:
        raise ValueError("expected positive line and UTF-16 column in file")
    row = rows[line-1]
    prefix = row.encode("utf-16-le")[:2*(col-1)]
    if len(prefix) != 2*(col-1):
        raise ValueError("column outside line")
    return row, len(prefix.decode("utf-16-le"))


def fallback(root, path, row, offset, env, pool=None):
    word = next((m.group() for m in re.finditer(r"\w+", row)
                 if m.start() <= offset < m.end()), None)
    if not word:
        return "text", [], True
    rg = tool(root, env, "rg")
    budget = 8 * 1024 * 1024
    batch, matches = [], []
    limited = False
    if pool is None:
        pool = (p for p in files(root) if p != path and p.suffix in EXT)
    for candidate in chain([path], pool):
        size = candidate.stat().st_size
        if size > budget or len(batch) == 512:
            limited = True
            break
        batch.append(candidate)
        budget -= size
    if rg:
        command = [rg, "--no-config", "--color=never", "-l", "-0", "-w", "-F", "--", word]
        try:
            output = subprocess.run(command + list(map(str, batch)), cwd=root, env=env,
                                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=5)
            if output.returncode in (0, 1):
                hits = set(output.stdout.split(b"\0"))
                batch = [p for p in batch if os.fsencode(p) in hits]
            else:
                rg = None
        except (OSError, subprocess.TimeoutExpired):
            rg = None
    pattern = re.compile(r"\b" + re.escape(word) + r"\b")
    for candidate in batch:
        with candidate.open(encoding="utf-8", errors="replace") as source:
            for number, content in enumerate(source, 1):
                if pattern.search(content):
                    matches.append({"path": str(candidate.relative_to(root)), "line": number})
                    if len(matches) == 50:
                        return "rg" if rg else "text", matches, True
    return "rg" if rg else "text", matches, limited


def query(root, relative, op, line, col, env=None, *, pool=None, server=None):
    rel = Path(relative)
    path = root / rel
    if (rel.is_absolute() or not all(map(allowed, rel.parts)) or rel.suffix not in EXT
            or path.resolve(strict=True) != path or not path.is_file()
            or path.stat().st_size > 1024 * 1024 or op not in OPS):
        raise ValueError("expected a relative supported source path up to 1 MiB")
    text = path.read_text(encoding="utf-8")
    row, offset = position(text, line, col)
    language = EXT[path.suffix]
    env = env or environment(root)
    name, *options = PROFILES[language][1]
    if language == 'python' and server is None:
        from project_environment import active
        server = active(root, 'pyright')
    executable = server or tool(root, env, name)
    response = {"language": language, "operation": op, "server": name}
    reason = "server_unavailable"
    if executable:
        try:
            method = "documentSymbol" if op == "symbols" else op
            language_id = {".tsx": "typescriptreact", ".jsx": "javascriptreact"}.get(
                path.suffix, language)
            result = lsp_client.query([executable, *options], root, path, language_id,
                                      text, method, line, col, env)
            if result:
                return dict(response, engine="lsp", result=result)
            reason = "no_semantic_result"
        except (EOFError, OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
            reason = "server_failed"
    engine, result, limited = fallback(root, path, row, offset, env, pool)
    return dict(response, engine=engine, reason=reason, result=result, limited=limited)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    actions = cli.add_subparsers(dest="action", required=True)
    actions.add_parser("scan").add_argument("root")
    lookup = actions.add_parser("query")
    lookup.add_argument("root")
    lookup.add_argument("file")
    lookup.add_argument("operation", choices=OPS)
    lookup.add_argument("line", type=int)
    lookup.add_argument("column", type=int)
    args = cli.parse_args()
    try:
        root = Path(args.root).resolve(strict=True)
        if not root.is_dir() or root == root.parent or root == Path.home():
            raise ValueError("expected a project directory")
        import session_scope as scope
        record = scope.active()
        if record and args.action == "scan" and str(root)==record["workspace"]:
            data = {name:scan(root/name) for name in record["folders"]}
            print(json.dumps(data,ensure_ascii=False))
            return 0
        scope.allowed(root,record)
        data = scan(root) if args.action == "scan" else query(
            root, args.file, args.operation, args.line, args.column)
        print(json.dumps(data, ensure_ascii=False))
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        print(json.dumps({"error": str(error)}))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
