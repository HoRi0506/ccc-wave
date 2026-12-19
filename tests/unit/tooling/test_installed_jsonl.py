import platform
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from .test_installed_accounting import _write_payload


_SCRIPT = r'''
import importlib
import json
from pathlib import Path
import sys

root = Path(sys.argv[1]).resolve()
mode = sys.argv[2]
scripts = root / "payload" / "scripts"
sys.path[:0] = [str(scripts / "wave"), str(scripts)]


def installed(name):
    module = importlib.import_module(name)
    origin = Path(module.__file__).resolve()
    assert scripts.resolve() in origin.parents, (name, origin)
    return module


native_metrics = installed("native_metrics")
native_calls = [0]
if mode == "missing":
    native_metrics._load = lambda: None
else:
    library = native_metrics._load()
    if mode == "old":
        if isinstance(library, dict):
            library.pop("ccc_jsonl_ends", None)
    else:
        assert isinstance(library, dict), "packaged native library did not load"
        original = library.get("ccc_jsonl_ends")
        assert callable(original), "packaged ccc_jsonl_ends export is missing"

        def wrapped(*args):
            result = original(*args)
            native_calls[0] += 1
            return result

        wrapped.argtypes = original.argtypes
        wrapped.restype = original.restype
        library["ccc_jsonl_ends"] = wrapped
    native_metrics._load = lambda: library

response_decode = installed("response_decode")


def check(raw, uses_export=False):
    expected = [json.loads(line) for line in raw.splitlines()]
    decoder_calls = [0]

    def decoder(line):
        decoder_calls[0] += 1
        return json.loads(line)

    before = native_calls[0]
    with response_decode.scope():
        actual = response_decode.decode(raw, decoder, lines=True)
        assert isinstance(actual, list), type(actual)
        assert actual == expected, (mode, len(raw), "decoded values differ")
        assert decoder_calls[0] == len(expected), (
            mode, len(raw), decoder_calls[0], len(expected)
        )
        after = native_calls[0]
        cached = response_decode.decode(raw, decoder, lines=True)
        assert cached == expected, (mode, len(raw), "cached values differ")
        assert decoder_calls[0] == len(expected), "cache repeated decoder calls"
        assert native_calls[0] == after, "cache repeated native calls"
    if mode == "native" and uses_export:
        assert after > before, (len(raw), len(expected), "export was not used")


def sized_rows(size, count, trailing):
    shell = b'{"value":""}'
    separators = count if trailing else count - 1
    width, extra = divmod(size - count * len(shell) - separators, count)
    assert width >= 0
    rows = [
        b'{"value":"' + b"x" * (width + (index < extra)) + b'"}'
        for index in range(count)
    ]
    raw = b"\n".join(rows) + (b"\n" if trailing else b"")
    assert len(raw) == size
    return raw


rows = [
    json.dumps({"index": index, "value": "x" * 280}).encode("utf-8")
    for index in range(4096)
]
raw = b"\n".join(rows)
assert (1 << 20) < len(raw) < (8 << 20)
check(raw, uses_export=True)
check(raw + b"\n", uses_export=True)
check(sized_rows(1 << 20, 4096, False), uses_export=True)
check(sized_rows(1 << 20, 4096, True), uses_export=True)
check(sized_rows(8 << 20, 8192, True), uses_export=True)
check(b"\r\n".join(rows) + b"\r\n")
check(sized_rows(2 << 20, 8193, True))

malformed = b"\n".join(rows + [b'{"broken":'])
expected_calls = len(malformed.splitlines())
try:
    json.loads(malformed.splitlines()[-1])
except json.JSONDecodeError as error:
    expected_error = (error.msg, error.doc, error.pos)
else:
    raise AssertionError("malformed fixture unexpectedly decoded")

decoder_calls = [0]


def decoder(line):
    decoder_calls[0] += 1
    return json.loads(line)


with response_decode.scope():
    try:
        response_decode.decode(malformed, decoder, lines=True)
    except json.JSONDecodeError as error:
        assert (error.msg, error.doc, error.pos) == expected_error
    else:
        raise AssertionError("late JSON error was swallowed")
assert decoder_calls[0] == expected_calls, (
    mode, "late JSON error repeated decoder calls", decoder_calls[0], expected_calls
)
print("packaged response_decode verified:", mode)
'''


class InstalledJsonlTests(unittest.TestCase):
    def test_packaged_response_decode(self):
        repository = Path(__file__).resolve().parents[3]
        machine = platform.machine().lower()
        include_dylib = sys.platform == "darwin" and machine == "arm64"
        linux_arch = {
            "x86_64": "x86_64",
            "amd64": "x86_64",
            "arm64": "arm64",
            "aarch64": "arm64",
        }.get(machine) if sys.platform == "linux" else None
        if linux_arch:
            self.assertIsNotNone(
                shutil.which("rustc"),
                "rustc is required for the packaged Linux native JSONL test",
            )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            _write_payload(repository, root, include_dylib)
            if linux_arch:
                from .test_installed_usage import _linux_library

                library = root / "payload" / "target" / "ccc-shared" / "libccc_metrics.so"
                library.parent.mkdir(parents=True, exist_ok=True)
                library.write_bytes(_linux_library(repository, linux_arch))
            modes = ["missing", "old"]
            if include_dylib or linux_arch:
                modes.append("native")
            for mode in modes:
                with self.subTest(mode=mode):
                    result = subprocess.run(
                        [sys.executable, "-I", "-B", "-c", _SCRIPT, str(root), mode],
                        cwd=str(root),
                        capture_output=True,
                        text=True,
                        timeout=180,
                        check=False,
                    )
                    self.assertEqual(
                        result.returncode,
                        0,
                        "packaged response_decode failed in {} mode\nstdout:\n{}"
                        "\nstderr:\n{}".format(mode, result.stdout, result.stderr),
                    )
                    self.assertIn(
                        "packaged response_decode verified: " + mode,
                        result.stdout,
                    )
