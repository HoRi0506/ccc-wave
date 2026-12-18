import os
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path, PurePosixPath


_CHILD = r'''
import sys
from pathlib import Path

root = Path(sys.argv[1])
mode = sys.argv[2]
scripts = root / "payload" / "scripts"
sys.path[:0] = [str(scripts / "wave"), str(scripts)]
import native_metrics as n

used = {"ccc_cost_sum": 0, "ccc_merge_count": 0}

def spy(name, function):
    def forward(*args):
        used[name] += 1
        return function(*args)
    return forward

if mode == "missing":
    n._load = lambda: None
else:
    exports = n._load()
    if mode == "old":
        if exports is not None:
            for name in used:
                exports.pop(name, None)
    elif mode == "native":
        assert exports is not None, "installed native library did not load"
        for name in used:
            assert name in exports, ("missing native export", name)
            exports[name] = spy(name, exports[name])
    else:
        raise AssertionError(mode)

import call_cost
import run_resources

for module in (n, call_cost, run_resources):
    assert Path(module.__file__).resolve().is_relative_to(scripts.resolve()), module

CAP = 9 * 10**15

def expected_total(calls, prior, values):
    if calls != sum(value is not None for value in values):
        return -1
    amounts = [prior] + [value for value in values if value is not None]
    if any(type(value) is not int or value < 0 for value in amounts):
        return -1
    total = sum(amounts)
    return total if total <= CAP else -1

cases = [
    (0, 0, []),
    (0, 0, [None]),
    (1, 0, [None]),
    (2, 9, [1, None, 2]),
    (0, None, []),
    (0, True, []),
    (0, False, []),
    (1, 0, [True]),
    (1, 0, [False]),
    (0, -1, []),
    (1, 0, [-1]),
    (0, 1 << 100, []),
    (1, 0, [1 << 100]),
    (0, CAP, []),
    (1, 0, [CAP]),
    (1, CAP - 1, [1]),
    (1, CAP, [1]),
    (2, 0, [CAP, 1]),
    (1, 0, [CAP + 1]),
    (1, 0, [0, 1]),
    (3, 0, [1, None, 2]),
    (None, 0, []),
    (0, 0, [None] * 513),
]
for size in (255, 256, 257, 513):
    values = [index % 7 for index in range(size)]
    cases.append((size, 5, values))
    cases.append((size, 5, values[:-1] + [None]))
    cases.append((size - 1, 5, values[:-1] + [None]))
    for invalid in (True, -1, 1 << 100):
        cases.append((size, 5, values[:-1] + [invalid]))
    cases.append((size, CAP - size, [1] * size))
    cases.append((size, CAP - size + 1, [1] * size))

for index, (calls, prior, values) in enumerate(cases):
    record = dict(revision=2, calls=calls,
                  pulse=dict(prior_cost=prior, costs=values))
    actual = call_cost.previous_total(record)
    expected = expected_total(calls, prior, values)
    assert actual == expected, (mode, "cost", index, actual, expected)

for size in (0, 1, 2, 255, 256, 257, 513):
    providers = [[[10, 1, None], [20, 5, None]]] * size
    writes = [[3, 4]] * size
    for idx in (0, 1):
        actual = run_resources._provider_written(providers, writes, idx)
        expected = size * (3 + idx) if size else None
        assert actual == expected, (mode, "writes", size, idx, actual, expected)
    if size:
        invalid_writes = [[3, 4]] * (size - 1) + [[11, 4]]
        actual = run_resources._provider_written(providers, invalid_writes, 0)
        assert actual is None, (mode, "late invalid write", size, actual)

providers = [
    [[10, 1, None], [20, 5, None]],
    [None, None],
    [[10, 1, None], [20, 5, None]],
]
writes = [[3, 4]] * 3
for idx, expected in ((0, 6), (1, 8)):
    actual = run_resources._provider_written(providers, writes, idx)
    assert actual == expected, (mode, "absent provider", idx, actual, expected)

if mode == "native":
    for name, count in used.items():
        assert count > 0, ("native export was not used", name)
'''


def _write_payload(repository, root, include_dylib):
    seen = set()
    python_files = 0
    wrote_dylib = False
    dylib = PurePosixPath("payload/target/ccc-shared/libccc_metrics.dylib")
    with tarfile.open(repository / "runtime" / "runtime.tar.gz", "r:gz") as archive:
        for member in archive:
            path = PurePosixPath(member.name)
            if path.is_absolute() or ".." in path.parts or "\\" in member.name:
                raise AssertionError(f"Unsafe archive path: {member.name!r}")
            if path in seen:
                raise AssertionError(f"Duplicate archive path: {member.name!r}")
            seen.add(path)
            if member.issym() or member.islnk():
                raise AssertionError(f"Archive link: {member.name!r}")
            if member.isdir():
                continue
            if not member.isfile():
                raise AssertionError(f"Nonregular archive entry: {member.name!r}")
            is_python = (
                path.parts[:2] == ("payload", "scripts")
                and path.suffix == ".py"
            )
            is_dylib = include_dylib and path == dylib
            if not (is_python or is_dylib):
                continue
            destination = root.joinpath(*path.parts)
            destination.parent.mkdir(parents=True, exist_ok=True)
            stream = archive.extractfile(member)
            if stream is None:
                raise AssertionError(f"Unreadable archive entry: {member.name!r}")
            with stream:
                destination.write_bytes(stream.read())
            python_files += int(is_python)
            wrote_dylib = wrote_dylib or is_dylib
    if not python_files:
        raise AssertionError("Archive contains no payload Python files")
    if include_dylib and not wrote_dylib:
        raise AssertionError("Archive contains no ARM64 metrics dylib")


class InstalledAccountingTests(unittest.TestCase):
    def test_isolated_installed_accounting(self):
        repository = Path(__file__).resolve().parents[3]
        machine = platform.machine().lower()
        arch = {"x86_64": "x86_64", "amd64": "x86_64",
                "aarch64": "arm64", "arm64": "arm64"}.get(machine)
        darwin_arm64 = sys.platform == "darwin" and arch == "arm64"
        linux_supported = sys.platform.startswith("linux") and arch is not None
        rustc = shutil.which("rustc") if linux_supported else None
        if linux_supported and os.environ.get("CI") and not rustc:
            self.fail("Linux CI requires rustc for installed accounting tests")
        with tempfile.TemporaryDirectory(prefix="installed-accounting-") as directory:
            root = Path(directory)
            _write_payload(repository, root, darwin_arm64)
            native_available = darwin_arm64
            if linux_supported and rustc:
                from .test_installed_usage import _linux_library

                library = root / "payload" / "target" / "ccc-shared" / "libccc_metrics.so"
                library.parent.mkdir(parents=True, exist_ok=True)
                library.write_bytes(_linux_library(repository, arch))
                native_available = True
            modes = ["missing", "old"]
            if native_available:
                modes.append("native")
            for mode in modes:
                with self.subTest(mode=mode):
                    result = subprocess.run(
                        [sys.executable, "-I", "-B", "-c", _CHILD, str(root), mode],
                        cwd=root,
                        capture_output=True,
                        text=True,
                        timeout=120,
                    )
                    self.assertEqual(
                        result.returncode, 0,
                        f"{mode}: exit {result.returncode}\n"
                        f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}",
                    )
