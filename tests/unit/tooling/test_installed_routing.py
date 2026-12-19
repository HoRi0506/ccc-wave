"""Check offline routing against the extracted installed native payload."""

import platform
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from .test_installed_accounting import _write_payload
from .test_installed_usage import _linux_library


_CHILD = r'''
import array
from importlib.util import find_spec
from pathlib import Path
import sys

repository, root = (Path(value).resolve() for value in sys.argv[1:3])
mode = sys.argv[3]
offline = repository / "tools" / "cache_analysis"
wave = root / "payload" / "scripts" / "wave"
sys.path[:0] = [str(offline), str(wave)]
assert sys.path[:2] == [str(offline), str(wave)]
spec = find_spec("native_metrics")
assert spec is not None
assert Path(spec.origin).resolve() == (wave / "native_metrics.py").resolve()
calls = []
sentinel = {"input": 1234567, "cached": 765432, "output": 987}
sentinel["hit"] = sentinel["cached"] / sentinel["input"]

if mode == "missing_ctypes":
    sys.modules["ctypes"] = None
elif mode == "missing_native":
    sys.modules["native_metrics"] = None
else:
    import native_metrics

    assert Path(native_metrics.__file__).resolve() == (
        wave / "native_metrics.py"
    ).resolve()
    bindings = native_metrics._load()
    assert isinstance(bindings, dict)
    original = bindings["ccc_cache_triples"]
    if mode == "old":
        del bindings["ccc_cache_triples"]
    else:
        def spy(*args):
            calls.append(args[0])
            if mode == "stub":
                result = original.restype()
                result.input = sentinel["input"]
                result.output = sentinel["output"]
                result.cached = sentinel["cached"]
                result.written = 0
                return result
            return original(*args)

        spy.restype = original.restype
        spy.argtypes = original.argtypes
        bindings["ccc_cache_triples"] = spy

import cache_usage
import cache_report

assert Path(cache_usage.__file__).resolve() == (offline / "cache_usage.py").resolve()
assert Path(cache_report.__file__).resolve() == (offline / "cache_report.py").resolve()


def make_flat(count):
    values = array.array("q")
    for index in range(count):
        values.extend(((index % 11) + 7, index % 7, (index % 5) + 1))
    return values


def expected(values):
    total_input = sum(values[0::3])
    total_cached = sum(values[1::3])
    return {
        "input": total_input,
        "cached": total_cached,
        "output": sum(values[2::3]),
        "hit": total_cached / total_input if total_input else None,
    }


def tuples(values):
    return (
        (values[index], values[index + 1], values[index + 2])
        for index in range(0, len(values), 3)
    )


if mode == "stub":
    calls.clear()
    assert cache_usage.summarize_auto(make_flat(256)) == sentinel
    assert calls == [256], calls
else:
    cases = (
        (0, []),
        (1, []),
        (255, []),
        (256, [256]),
        (257, [256, 1]),
        (513, [256, 256, 1]),
    )
    for count, native_calls in cases:
        values = make_flat(count)
        calls.clear()
        result = cache_usage.summarize_auto(values)
        assert result == expected(values), (mode, count, result, expected(values))
        wanted = native_calls if mode == "real" else []
        assert calls == wanted, (mode, count, calls, wanted)

    values = make_flat(513)
    values[256 * 3] = 600000000000
    values[257 * 3] = 600000000000
    assert sum(values[256 * 3:512 * 3:3]) > 10**12
    calls.clear()
    result = cache_usage.summarize_auto(values)
    assert result == expected(values), (mode, result, expected(values))
    wanted = [256, 256, 1] if mode == "real" else []
    assert calls == wanted, (mode, calls, wanted)

for cells in (769, 770):
    calls.clear()
    try:
        cache_usage.summarize_auto(array.array("q", [1] * cells))
    except ValueError:
        pass
    else:
        raise AssertionError((mode, "accepted malformed array", cells))
    assert calls == [], (mode, cells, calls)

before = make_flat(513)
after = make_flat(257)
calls.clear()
report = cache_report.compare(tuples(before), tuples(after))
assert report["before"] == expected(before), (mode, report)
assert report["after"] == expected(after), (mode, report)
assert calls == [], (mode, "tuple generators dispatched", calls)
'''


class InstalledRoutingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repository = Path(__file__).resolve().parents[3]
        cls.temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.root = Path(cls.temporary.name).resolve()
        system = platform.system()
        machine = platform.machine().lower()
        cls.mac_native = system == "Darwin" and machine in ("arm64", "aarch64")
        cls.linux_arch = None
        if system == "Linux":
            if machine in ("aarch64", "arm64"):
                cls.linux_arch = "arm64"
            elif machine in ("amd64", "x86_64"):
                cls.linux_arch = "x86_64"
        _write_payload(cls.repository, cls.root, cls.mac_native)

    def run_mode(self, mode):
        result = subprocess.run(
            [
                sys.executable, "-I", "-B", "-c", _CHILD,
                str(self.repository), str(self.root), mode,
            ],
            cwd=self.root,
            capture_output=True,
            text=True,
            timeout=120,
        )
        self.assertEqual(
            result.returncode, 0,
            "mode: {}\nstdout:\n{}\nstderr:\n{}".format(
                mode, result.stdout, result.stderr
            ),
        )

    def test_python_fallbacks(self):
        for mode in ("missing_ctypes", "missing_native"):
            with self.subTest(mode=mode):
                self.run_mode(mode)

    def test_native_payload(self):
        if self.linux_arch is not None:
            self.assertIsNotNone(
                shutil.which("rustc"),
                "rustc is required for supported Linux installed routing tests",
            )
            library = self.root / "payload" / "target" / "ccc-shared" / "libccc_metrics.so"
            library.parent.mkdir(parents=True, exist_ok=True)
            library.write_bytes(_linux_library(self.repository, self.linux_arch))
        elif not self.mac_native:
            self.skipTest("native payload requires macOS arm64 or supported Linux")
        for mode in ("real", "old", "stub"):
            with self.subTest(mode=mode):
                self.run_mode(mode)
