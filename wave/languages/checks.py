"""Local checks for trusted trees only. A scratch copy is not an OS sandbox."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET


GROUPS = {
    "python": {".py", ".pyi"}, "native": {".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp", ".hxx"},
    "java": {".java"}, "node": {".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".mts", ".cts"},
    "go": {".go"}, "rust": {".rs"},
}
SKIP = {"node_modules", "build", "vendor", "dist", "out", "target", "venv", "__pycache__",
        "generated", "third_party", "bin", "obj", "deriveddata", "surefire-reports", "test-results",
        "coverage", "cache", "cmakefiles", "secrets", "credentials", "id_rsa", "id_ed25519"}
PRIVATE = re.compile(r"(^|[-_.])(secret[s]?|tokens?|credentials?|passwords?|env|private)([-_.]|$)")
EXIT = {"verified": 0, "anchor": 2, "sinking": 1}


def excluded(path):
    name = path.name.lower()
    return (name.startswith((".", "cmake-build-")) or name in SKIP or PRIVATE.search(name)
            or name.endswith((".key", ".pem", ".pfx", ".p12", ".jks", ".pyc", ".o", ".class"))
            or path.is_symlink())


def stage(root, dest, files):
    """Validate every component even on a case-insensitive filesystem."""
    if not root.is_dir() or root in (Path.home().resolve(), Path(root.anchor), *dest.parents):
        raise ValueError("choose a project directory")
    groups = {}
    for name in files:
        path = Path(name)
        if path.is_absolute() or ".." in path.parts or not (root / path).is_file():
            raise ValueError("invalid relative file")
        group = next((k for k, v in GROUPS.items() if path.suffix.lower() in v), None)
        if not group or any(excluded(root / part) for part in (path, *path.parents) if part.parts):
            raise ValueError("unsupported or excluded file")
        groups.setdefault(group, []).append("./" + path.as_posix())
    if not groups:
        raise ValueError("specify at least one source file")
    total = count = 0
    for location, dirs, names in os.walk(root, onerror=raise_error):
        parent = Path(location)
        dirs[:] = [d for d in dirs if not excluded(parent / d)]
        folder = dest / parent.relative_to(root)
        folder.mkdir()
        for name in names:
            src = parent / name
            if excluded(src) or not src.is_file() or src.stat().st_nlink != 1:
                continue
            count += 1
            total += src.stat().st_size
            if total > 64 * 1024 * 1024 or count > 10000:
                raise ValueError("preview project limit exceeded")
            shutil.copy(src, folder / name)
    if any(not (dest / f).is_file() for f in files):
        raise ValueError("unavailable or linked source")
    return groups


def raise_error(error):
    raise error


def use_pytest(root):
    if any((root / f).is_file() for f in ("pytest.ini", "conftest.py", "tests/conftest.py")):
        return True
    config = root / "pyproject.toml"
    if config.is_file() and "[tool.pytest" in config.read_text():
        return True
    markers = re.compile(rb"^(?:from pytest |import pytest|(?:async )?def test_)", re.M)
    return any(markers.search(p.read_bytes()) for p in root.rglob("*.py")
               if p.name.startswith("test") or p.name.endswith("_test.py"))


def commands(group, sources, root):
    """Emit fixed argv lists with a test-count detector where applicable."""
    if group == "python":
        yield [sys.executable, "-B", "-m", "py_compile", *sources], None
        tests = "tests" if (root / "tests").is_dir() else "."
        if use_pytest(root):
            from tool_paths import pytest_python
            yield [pytest_python() or sys.executable, "-B", "-m", "pytest", "-q"], r"(\d+) passed"
        else:
            yield [sys.executable, "-B", "-m", "unittest", "discover", "-s", tests], "unittest"
    elif group == "native":
        if (root / "CMakeLists.txt").is_file():
            yield ["cmake", "-S", ".", "-B", "build", "-DFETCHCONTENT_FULLY_DISCONNECTED=ON"], None
            yield ["cmake", "--build", "build"], None
            yield ["ctest", "--test-dir", "build"], "ctest"
        else:
            for file in sources:
                compiler = "cc" if file.endswith((".c", ".h")) else "c++"
                yield [compiler, "-fsyntax-only", file], None
    elif group == "java":
        if (root / "pom.xml").is_file():
            yield ["mvn", "-o", "test"], "xml"
        elif any((root / f).is_file() for f in ("build.gradle", "build.gradle.kts")):
            yield ["gradle", "--offline", "--no-daemon", "test"], "xml"
        else:
            yield ["javac", *sources], None
    elif group == "node":
        if any(s.endswith((".ts", ".tsx", ".jsx", ".mts", ".cts")) for s in sources):
            flags = [] if (root / "tsconfig.json").exists() else sources
            yield ["tsc", "--noEmit", *flags], None
        for source in sources:
            if source.endswith((".js", ".mjs", ".cjs")):
                yield ["node", "--check", source], None
        yield ["node", "--test", "--test-reporter=tap"], r"^# pass (\d+)"
    elif group == "go":
        yield ["go", "test", "-count=1", "-json", "./..."], "go"
    elif group == "rust":
        yield ["cargo", "clippy", "--offline", "--locked", "--all-targets", "--", "-D", "warnings"], None
        yield ["cargo", "test", "--offline", "--locked", "--all-targets"], r"test result: ok\. (\d+) passed"


def passed(detector, output, root):
    if detector == "ctest":
        return len(re.findall(r"^\s*\d+/\d+ Test\s+#\d+: .*\.\s+Passed\s+", output, re.M))
    if detector == "xml":
        return sum(1 for path in root.rglob("TEST-*.xml")
                   if {"surefire-reports", "test-results"}.intersection(path.parts)
                   for test in ET.parse(path).iter("testcase")
                   if not any(test.find(tag) is not None for tag in ("failure", "error", "skipped")))
    if detector == "go":
        rows = [json.loads(line) for line in output.splitlines() if line.startswith("{")]
        return sum(1 for row in rows if row.get("Test") and row.get("Action") == "pass")
    if detector == "unittest":
        match = re.search(r"^Ran (\d+) tests? in ", output, re.M)
        skipped = re.search(r"skipped=(\d+)", output)
        return int(match[1]) - (int(skipped[1]) if skipped else 0) if match else 0
    return sum(map(int, re.findall(detector, output, re.M)))


def environment(root, source):
    from tool_paths import paths as resolved_paths
    paths = resolved_paths(source) if os.environ.get("PATH") else []
    return dict(PATH=os.pathsep.join(paths), HOME=str(root.parent), TMPDIR=str(root.parent),
                RUSTUP_HOME=str(Path.home() / ".rustup"), GOPROXY="off", GOTOOLCHAIN="local",
                PYTHONNOUSERSITE="1", PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", LC_ALL="C")


def check_group(root, env, group, files, checks, *, lease_fd=None, interpreter=None):
    for args, detector in commands(group, files, root):
        if group == 'python' and interpreter:
            args[0] = interpreter
        tool = args[3] if group == "python" else Path(args[0]).name
        item = dict(name=group + "/" + tool, state="anchor", exit_code=None)
        checks.append(item)
        try:
            with tempfile.TemporaryFile() as log:
                done = subprocess.run(args, stdin=subprocess.DEVNULL, stdout=log,
                                      stderr=subprocess.STDOUT, cwd=root, env=env,
                                      pass_fds=() if lease_fd is None else (lease_fd,))
                log.seek(max(0, log.tell() - 1024 * 1024))
                output = log.read().decode("utf-8", "replace")
        except FileNotFoundError:
            item["detail"] = "tool missing"
            return
        item["exit_code"] = done.returncode
        if done.returncode:
            if ("pytest" in args and (done.returncode == 5 or "No module named pytest" in output)
                    or (detector == "unittest" and done.returncode == 5
                        and re.search(r"^Ran 0 tests in ", output, re.M))
                    or "Unable to locate a Java Runtime" in output):
                item["detail"] = "tool or tests unavailable"
            else:
                item.update(state="sinking", detail="command failed")
            return
        if detector:
            n = passed(detector, output, root)
            item["tests_passed"] = n
            if n <= 0:
                item["detail"] = "no passing tests found"
                return
        item.update(state="verified", detail="tests passed" if detector else "static check or build")
    if not detector:
        checks.append(dict(name=group + "/tests", state="anchor", exit_code=None,
                           detail="only static checks available"))


def replace_candidates(dest, files, overrides):
    if overrides is None:
        return
    if not isinstance(overrides, dict) or not overrides.keys() <= set(files):
        raise ValueError("candidate outside declared paths")
    targets = set()
    for name, text in overrides.items():
        target = dest / name
        if not target.is_file() or not target.resolve().is_relative_to(dest):
            raise ValueError("missing staged candidate")
        identity = target.stat().st_ino
        if identity in targets or not isinstance(text, str) or "\0" in text:
            raise ValueError("duplicate or invalid candidate")
        targets.add(identity)
        data = text.encode("utf-8")
        if len(data) > 1048576:
            raise ValueError("candidate exceeds 1 MiB")
        target.write_bytes(data)


def run(root, files, overrides=None, *, expected_tree=None, lease_fd=None):
    checks = []
    try:
        files = list(files)
        import session_scope as scope
        source = Path(root).resolve(strict=True)
        scope.allowed(source,scope.active())
        with tempfile.TemporaryDirectory(prefix="ccc-check-") as work:
            dest = Path(work).resolve() / "project"
            groups = stage(source, dest, files)
            if expected_tree is not None:
                from combined_scope import validate_tree
                validate_tree(dest, expected_tree)
            replace_candidates(dest, files, overrides)
            if expected_tree is not None:
                for name, text in overrides.items():
                    if (dest / name).read_bytes() != text.encode('utf-8'):
                        raise ValueError('candidate bytes changed')
            env = environment(dest, source)
            for group, sources in groups.items():
                options = {} if lease_fd is None else dict(lease_fd=lease_fd)
                if group == 'python':
                    from project_environment import active
                    interpreter = active(source, 'python3')
                    if interpreter:
                        options['interpreter'] = interpreter
                check_group(dest, env, group, sources, checks, **options)
    except (OSError, TypeError, ValueError, RuntimeError, ET.ParseError) as exc:
        return dict(state="anchor", checks=checks, detail=type(exc).__name__)
    states = {item["state"] for item in checks}
    state = next(s for s in ("sinking", "anchor", "verified") if s in states)
    return dict(state=state, checks=checks)


if __name__ == "__main__":
    result = run(sys.argv[1] if len(sys.argv) > 1 else ".", sys.argv[2:])
    print(json.dumps(result))
    sys.exit(EXIT[result["state"]])
