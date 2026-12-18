"""Replay synthetic usage against the committed, isolated runtime payload."""

import importlib.util
import os
import platform
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import textwrap
import unittest


SCRIPT_PATHS = (
    "payload/scripts/perf_observe.py",
    "payload/scripts/cgo_usage.py",
    "payload/scripts/cgo_codex.py",
    "payload/scripts/cgo_status.py",
    "payload/scripts/cgo_live.py",
    "payload/scripts/odyssey_host.py",
    "payload/scripts/wave/agent_cost.py",
    "payload/scripts/wave/native_metrics.py",
    "payload/scripts/wave/batch_counts.py",
    "payload/examples/managed_repair/transport.py",
)
DYLIB_PATH = "payload/target/ccc-shared/libccc_metrics.dylib"
LINUX_LIBRARY_PATH = "payload/target/ccc-shared/libccc_metrics.so"
INSTALL_NAME = "@rpath/libccc_metrics.dylib"


def _linux_library(repository, arch):
    spec = importlib.util.spec_from_file_location(
        "_installed_usage_metrics_build",
        repository / "tools/packaging/metrics_build.py",
    )
    if spec is None or spec.loader is None:
        raise ImportError("Cannot load repository metrics_build.py")
    module = importlib.util.module_from_spec(spec)
    previous = sys.modules.get(spec.name)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
        return module.linux_library(arch)
    finally:
        if previous is None:
            sys.modules.pop(spec.name, None)
        else:
            sys.modules[spec.name] = previous


CHILD = textwrap.dedent(
    r'''
    from pathlib import Path
    import ctypes
    import json
    import random
    import sys
    import unittest

    root = Path(sys.argv[1]).resolve()
    require_native = sys.argv[2] == "1"
    scripts = root / "payload/scripts"
    sys.path[:0] = [str(scripts / "wave"), str(scripts)]

    import native_metrics

    # Patch before importing consumers, including any import-time bindings.
    if not require_native:
        native_metrics._load = lambda: None

    import agent_cost
    import perf_observe
    import cgo_usage

    check = unittest.TestCase()
    if require_native:
        loaded = native_metrics._load()
        check.assertIsInstance(loaded, dict)
        names = set(loaded)
        names.update(getattr(value, "__name__", None) for value in loaded.values())
        check.assertIn("ccc_usage_input", names)
        check.assertIn("ccc_report_pairs", names)
        hit = loaded["ccc_hit"]
        merge_count = loaded["ccc_merge_count"]
        for function, arity in ((hit, 3), (merge_count, 2)):
            check.assertEqual(tuple(function.argtypes or ()), (ctypes.c_int64,) * arity)
            check.assertIs(function.restype, ctypes.c_int64)
        def hit_cases():
            for input_tokens in range(1, 513):
                for cached in range(input_tokens + 1):
                    yield input_tokens, cached
            for input_tokens in (2000, 20000, 10**12, 10**12 - 1):
                for cached in range(1, 1001):
                    yield input_tokens, cached
            rng = random.Random(218)
            for _ in range(25000):
                input_tokens = rng.randint(1, 10**12)
                yield input_tokens, rng.randint(0, input_tokens)
        for input_tokens, cached in hit_cases():
            for digits in (1, 2):
                check.assertEqual(
                    hit(input_tokens, cached, digits) / 10**digits,
                    round(100 * cached / input_tokens, digits),
                    (input_tokens, cached, digits),
                )
        for args in ((0, 0, 1), (-1, 0, 1), (10**12 + 1, 0, 1),
                     (1, 2, 1), (10**12, 10**12 + 1, 2), (1, 0, -1), (1, 0, 3)):
            check.assertEqual(hit(*args), -1, args)
        for args, expected in (((10**12 - 1, 1), 10**12),
                               ((10**12, 1), -1), ((-1, 1), -1), ((1, -1), -1)):
            check.assertEqual(merge_count(*args), expected, args)
        if sys.platform.startswith("linux"):
            usage_input = loaded["ccc_usage_input"]
            usage_input.argtypes = [ctypes.c_int64] * 3
            usage_input.restype = ctypes.c_int64
            check.assertEqual(usage_input(10, 3, 4), 17)
    else:
        check.assertIsNone(native_metrics._load())

    def encoded(value):
        return json.dumps(value).encode("utf-8")

    def codex_line(input_tokens=10, cached_input_tokens=3):
        return encoded({
            "type": "turn.completed",
            "usage": {
                "input_tokens": input_tokens,
                "cached_input_tokens": cached_input_tokens,
                "output_tokens": 2,
            },
        })

    def claude_line(input_tokens=10):
        return encoded({
            "usage": {
                "input_tokens": input_tokens,
                "cache_read_input_tokens": 3,
                "cache_creation_input_tokens": 4,
                "output_tokens": 2,
            },
        })

    def replay(provider, raw_bytes, expected):
        token = cgo_usage._active.set({"provider": provider})
        try:
            check.assertEqual(perf_observe.tokens(provider, raw_bytes), expected)
            check.assertIsNone(cgo_usage.observe(provider, raw_bytes))
            state = cgo_usage._active.get()
            if expected is None:
                check.assertNotIn("usage", state)
            else:
                check.assertIn("usage", state)
                check.assertEqual(state["usage"], expected)
        finally:
            cgo_usage._active.reset(token)

    def run_cases():
        replay("codex", codex_line(), {
            "input": 10, "cached": 3, "output": 2, "cache_write": None,
        })
        replay("codex", codex_line(cached_input_tokens=11), None)
        completed = codex_line()
        replay("codex", completed + b"\n" + completed, None)
        replay("claude", claude_line(), {
            "input": 17, "cached": 3, "output": 2, "cache_write": 4,
        })
        replay("claude", claude_line(input_tokens=2**63), {
            "input": 2**63 + 7, "cached": 3, "output": 2, "cache_write": 4,
        })

    run_cases()
    '''
)


class InstalledUsageTests(unittest.TestCase):
    def test_committed_runtime_usage_replay(self):
        repository = Path(__file__).resolve().parents[3]
        archive_path = repository / "runtime/runtime.tar.gz"
        allowed = set(SCRIPT_PATHS) | {DYLIB_PATH}
        contents = {}
        with tarfile.open(archive_path, "r:gz") as archive:
            for member in archive:
                if member.name not in allowed:
                    continue
                self.assertNotIn(member.name, contents, member.name)
                self.assertTrue(member.isfile(), member.name)
                self.assertFalse(member.issym() or member.islnk(), member.name)
                stream = archive.extractfile(member)
                self.assertIsNotNone(stream, member.name)
                with stream:
                    contents[member.name] = stream.read()
        self.assertEqual(set(contents), allowed)
        self.assertIn(INSTALL_NAME.encode("ascii") + b"\0", contents[DYLIB_PATH])
        compile(
            contents["payload/scripts/perf_observe.py"],
            "payload/scripts/perf_observe.py",
            "exec",
        )

        machine = platform.machine().lower()
        darwin_native = (
            sys.platform == "darwin" and machine in {"arm64", "aarch64"}
        )
        linux_native = (
            sys.platform.startswith("linux")
            and machine in {"x86_64", "amd64", "aarch64", "arm64"}
        )
        if linux_native and shutil.which("rustc") is None:
            if os.environ.get("CI", "").lower() == "true":
                self.fail("rustc is required for installed usage replay on Linux CI")
            linux_native = False
        require_native = darwin_native or linux_native
        with tempfile.TemporaryDirectory(prefix="installed-usage-") as temporary:
            root = Path(temporary).resolve()
            paths = SCRIPT_PATHS + ((DYLIB_PATH,) if darwin_native else ())
            for relative in paths:
                destination = root / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(contents[relative])

            if linux_native:
                arch = "arm64" if machine in {"aarch64", "arm64"} else "x86_64"
                destination = root / LINUX_LIBRARY_PATH
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(_linux_library(repository, arch))

            if darwin_native:
                result = subprocess.run(
                    ["otool", "-D", str(root / DYLIB_PATH)],
                    check=True,
                    cwd=root,
                    capture_output=True,
                    text=True,
                )
                lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
                self.assertEqual(lines[1:], [INSTALL_NAME])

            # Each mode gets fresh imports; fallback is patched before consumers load.
            modes = (True, False) if require_native else (False,)
            for native in modes:
                with self.subTest(native=native):
                    subprocess.run(
                        [sys.executable, "-I", "-B", "-c", CHILD, str(root),
                         "1" if native else "0"],
                        check=True,
                        cwd=root,
                    )
