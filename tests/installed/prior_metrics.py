"""Opt-in compatibility checks against a pinned prior Rust metrics library."""

import ctypes
import os
from pathlib import Path
import subprocess
import sys
from unittest import mock

import phase_cases


COMMIT = "646d8d10fb294e0ada9ff27715e7ef92b5a37136"
ORIGIN = "https://github.com/HoRi0506/ccc-wave.git"
BODY_FUNCTIONS = ("ccc_reply_diagnostic", "ccc_reply_boundary", "ccc_reply_body")


def build(root):
    """Build inside the caller's private temporary root before clearing its env."""
    if os.environ.get("GITHUB_ACTIONS") != "true" and os.environ.get("CCC_TEST_PRIOR") != "1":
        return None
    if sys.platform == "darwin":
        suffix = ".dylib"
    elif sys.platform.startswith("linux"):
        suffix = ".so"
    else:
        raise RuntimeError("Prior metrics build requires macOS or Linux")
    root = Path(root).resolve(strict=True)
    repository = root / "prior-metrics"
    repository.mkdir(mode=0o700)
    output = root / ("prior" + suffix)
    environment = {
        name: value for name, value in os.environ.items()
        if not name.startswith("GIT_")
    }

    def git(*arguments, capture=False):
        return subprocess.run(
            ["git"] + list(arguments), cwd=str(repository), env=environment,
            check=True, stdout=subprocess.PIPE if capture else None, text=True,
        )

    git("init")
    git("remote", "add", "origin", ORIGIN)
    git("fetch", "--filter=blob:none", "--no-tags", "--depth=1", "origin", COMMIT)
    fetched = git("rev-parse", "--verify", "FETCH_HEAD", capture=True).stdout.strip()
    if fetched != COMMIT:
        raise RuntimeError("Prior metrics FETCH_HEAD mismatch: " + fetched)
    git("checkout", COMMIT, "--", "src")
    subprocess.run(
        ["rustc", "--edition=2024", "--crate-type", "cdylib",
         "--crate-name", "ccc_metrics", "-C", "opt-level=3", "-C", "panic=abort",
         "src/lib.rs", "-o", str(output)],
        cwd=str(repository), env=environment, check=True,
    )
    if not output.is_file():
        raise RuntimeError("Prior metrics build did not produce: " + str(output))
    return output


def spy_function(name, original, calls):
    def wrapper(*args, **kwargs):
        calls[name] += 1
        return original(*args, **kwargs)

    wrapper.argtypes = original.argtypes
    wrapper.restype = original.restype
    return wrapper


def check_body(mode, response_decode, cgo_codex, calls, selected, build_frames, require):
    cases = (
        ("reasoning only", 0, False, "codex.message_missing"),
        ("multiple messages", 2, False, "codex.message_multiple"),
        ("invalid tool after multiple", 2, True, "codex.event"),
    )
    for case, count, invalid_tool, wanted in cases:
        frames = build_frames(128, ())
        for index in range(2, 2 + count):
            frames[index] = {
                "type": "item.completed",
                "item": {
                    "type": "agent_message", "id": "msg_{}".format(index),
                    "text": "text {}".format(index),
                },
            }
        if invalid_tool:
            frames[4] = {
                "type": "item.completed",
                "item": {"type": "invalid_tool", "id": "tool_invalid"},
            }
        label = "{}: {} with 128 frames".format(mode, case)
        before = dict(calls)

        def legacy(*args, **kwargs):
            raise RuntimeError(label + ": legacy classifier was invoked")

        with mock.patch.object(cgo_codex, "_classify", side_effect=legacy):
            with response_decode.scope():
                actual = response_decode.diagnose(frames, cgo_codex._classify)
        require(actual == wanted, "{}: expected {!r}, got {!r}".format(label, wanted, actual))
        phase_cases.check_deltas(
            calls, before, BODY_FUNCTIONS, selected, label, require,
        )


def run_checks(path, response_decode, native_metrics, cgo_codex, build_frames, jsonl, require):
    library = ctypes.CDLL(str(path))
    old = native_metrics._bind(library)
    require(isinstance(old, dict), "Prior metrics did not bind a dictionary")
    version = old.get("ccc_version")
    require(callable(version), "Required prior native function missing: ccc_version")
    version_argtypes = getattr(version, "argtypes", None)
    require(
        version_argtypes is not None and tuple(version_argtypes) == (),
        "Prior ccc_version argtypes must be empty, got {!r}".format(version_argtypes),
    )
    version_restype = getattr(version, "restype", None)
    require(
        version_restype is ctypes.c_int64,
        "Prior ccc_version restype must be c_int64, got {!r}".format(version_restype),
    )
    version_result = version()
    require(
        version_result == 1,
        "Prior metrics version must be 1, got {!r}".format(version_result),
    )
    for name in ("ccc_reply_diagnostic", "ccc_reply_boundary"):
        require(callable(old.get(name)), "Required prior native function missing: " + name)
    require("ccc_reply_body" not in old and not hasattr(library, "ccc_reply_body"),
            "Prior metrics unexpectedly provides ccc_reply_body")
    calls = {name: 0 for name in BODY_FUNCTIONS}
    observed = dict(old)
    for name in BODY_FUNCTIONS:
        if name in old:
            observed[name] = spy_function(name, old[name], calls)
    with mock.patch.object(native_metrics, "_functions", observed):
        phase_cases.run_checks(
            "prior metrics", response_decode, cgo_codex, None, build_frames, jsonl, require,
        )
        check_body(
            "prior metrics", response_decode, cgo_codex, calls,
            "ccc_reply_diagnostic", build_frames, require,
        )
    print("PASS: prior metrics")
