"""Offline regression checks against an installed CCC binary (Python 3.9)."""

import ctypes
import importlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest import mock
import uuid
import binding_audit
import installed_fork_numbers
import installed_reply_parity
import installed_route_parity
import installed_usage_parity
import phase_cases
import prior_metrics
from prior_metrics import spy_function


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def jsonl(events):
    return "\n".join(json.dumps(event) for event in events).encode("utf-8")


def completed(cached=2):
    return {
        "type": "turn.completed",
        "usage": {
            "input_tokens": 10,
            "cached_input_tokens": cached,
            "output_tokens": 1,
        },
    }


def check_tokens(mode, response_decode, perf_observe, calls):
    expected = dict(input=10, cached=2, output=1, cache_write=None)
    cases = (
        ("valid", [completed()], expected),
        ("missing completed event", [], None),
        ("missing usage", [{"type": "turn.completed"}], None),
        ("duplicate", [completed(), completed()], None),
        ("cached exceeds input", [completed(cached=11)], None),
    )
    for padding in (15, 16, 63, 64):
        for case, tail, wanted in cases:
            events = [{} for _ in range(padding)] + tail
            raw = jsonl(events)
            before = calls["ccc_turn_index"] if calls is not None else 0
            with response_decode.scope():
                actual = perf_observe.tokens("codex", raw)
            label = "{}: {} with {} events".format(mode, case, len(events))
            require(actual == wanted, "{}: expected {!r}, got {!r}".format(label, wanted, actual))
            if calls is not None and case == "valid":
                invoked = calls["ccc_turn_index"] - before
                if padding < 64:
                    require(invoked == 0, label + ": native index was invoked")
                else:
                    require(invoked == 1, label + ": expected one native index call")


def check_rejections(mode, response_decode, cgo_codex, calls):
    prefix = [
        {"type": "thread.started", "thread_id": str(uuid.UUID(int=1))},
        {"type": "turn.started"},
    ]
    for event_type, code in (
        ("turn.failed", "codex.turn_failed"),
        ("turn.completed", "codex.message_missing"),
    ):
        raw = jsonl(prefix + [{"type": event_type}])
        before = calls["ccc_reply_diagnostic"] if calls is not None else 0
        label = "{}: {}".format(mode, event_type)
        with response_decode.scope():
            try:
                cgo_codex.parse(raw)
            except cgo_codex.CodexResponseError as error:
                actual = cgo_codex.failure_code(error)
                require(actual == code, "{}: expected {!r}, got {!r}".format(label, code, actual))
            else:
                raise RuntimeError(label + ": rejected reply unexpectedly parsed")
        if calls is not None:
            require(calls["ccc_reply_diagnostic"] > before,
                    label + ": native reply diagnostic was skipped")


def agent_message(index, phase):
    item = {"type": "agent_message", "id": "msg_{}".format(index), "text": "text {}".format(index)}
    if phase is not None:
        item["phase"] = phase
    return {"type": "item.completed", "item": item}


def build_frames(length, messages):
    frames = [{"type": "item.completed", "item": {
        "type": "reasoning", "id": "rs_{}".format(index), "text": "thinking",
    }} for index in range(length)]
    frames[0] = {"type": "thread.started", "thread_id": str(uuid.UUID(int=1))}
    frames[1] = {"type": "turn.started"}
    frames[-1] = completed()
    for index, phase in messages:
        frames[index] = agent_message(index, phase)
    return frames


def selection_cases():
    """Rows: label, frame length, (index, phase) messages, mask delta, keep list."""
    rows = [
        ("phased pair", n, ((2, "commentary"), (n - 2, "final_answer")), int(32 <= n <= 63), False)
        for n in (31, 32, 63, 64)
    ]
    return rows + [
        ("single final", 32, ((30, "final_answer"),), 0, False),
        ("unphased pair", 32, ((2, None), (30, None)), 0, True),
        ("phased triple", 32, ((2, "commentary"), (3, "commentary"), (30, "final_answer")), 1, False),
        ("phased quad", 32, ((2, "commentary"), (3, "commentary"), (4, "commentary"),
                             (30, "final_answer")), 0, False),
    ]


def check_selection(mode, response_decode, cgo_codex, calls):
    for case, length, messages, delta, keep in selection_cases():
        frames = build_frames(length, messages)
        snapshot = list(frames)
        dropped = {index for index, phase in messages if phase == "commentary"}
        wanted = [index for index in range(length) if index not in dropped]
        positions = {id(frame): index for index, frame in enumerate(frames)}
        before = calls["ccc_phase_drop_mask"] if calls is not None else 0
        with response_decode.scope():
            actual = response_decode.select_messages(frames, cgo_codex._final_only)
        label = "{}: select {} with {} frames".format(mode, case, length)
        require(isinstance(actual, list), label + ": result is not a list")
        require(len(frames) == len(snapshot) and all(
            left is right for left, right in zip(frames, snapshot)
        ), label + ": input frames were mutated")
        got = [positions.get(id(frame)) for frame in actual]
        require(got == wanted, "{}: expected indices {!r}, got {!r}".format(label, wanted, got))
        if keep:
            require(actual is frames, label + ": original list identity was not retained")
        elif dropped:
            require(actual is not frames, label + ": result reused the input list")
        if calls is not None:
            invoked = calls["ccc_phase_drop_mask"] - before
            require(invoked == delta, "{}: expected mask delta {}, got {}".format(label, delta, invoked))


def run_checks(response_decode, native_metrics, perf_observe, cgo_codex):
    loaded = native_metrics._load()
    require(isinstance(loaded, dict), "Native metrics did not load a dictionary")
    original = dict(loaded)
    required = phase_cases.REQUIRED_FUNCTIONS + ("ccc_reply_body", "ccc_reply_thread")
    for name in required:
        require(callable(original.get(name)), "Required native function missing: " + name)
    thread = original["ccc_reply_thread"]
    argtypes = getattr(thread, "argtypes", None)
    require(argtypes is not None and tuple(argtypes) == (ctypes.c_char_p, ctypes.c_int64),
            "Current ccc_reply_thread argtypes must be (c_char_p, c_int64), got {!r}".format(argtypes))
    require(getattr(thread, "restype", None) is ctypes.c_int64, "Current ccc_reply_thread restype must be c_int64")
    calls = {name: 0 for name in required}
    actual = dict(original)
    for name in required:
        actual[name] = spy_function(name, original[name], calls)
    legacy = {name: function for name, function in original.items() if name not in required}
    for mode, mapping, observed in (
        ("actual", actual, calls),
        ("without event functions", legacy, None),
        ("without native metrics", None, None),
    ):
        with mock.patch.object(native_metrics, "_functions", mapping):
            check_tokens(mode, response_decode, perf_observe, observed)
            check_rejections(mode, response_decode, cgo_codex, observed)
            check_selection(mode, response_decode, cgo_codex, observed)
            phase_cases.run_checks(
                mode, response_decode, cgo_codex, observed, build_frames, jsonl, require,
            )
            if mode == "actual":
                prior_metrics.check_body(
                    mode, response_decode, cgo_codex, observed,
                    "ccc_reply_body", build_frames, require,
                )
                prior_metrics.check_thread(
                    mode, response_decode, cgo_codex, observed,
                    "ccc_reply_thread", build_frames, require,
                )
        print("PASS: " + mode)


def main():
    require(len(sys.argv) == 2, "Usage: installed_event_summary.py ABSOLUTE_CCC_BINARY")
    supplied = Path(sys.argv[1])
    require(supplied.is_absolute(), "CCC binary path must be absolute")
    binary = supplied.resolve()
    require(binary.is_file(), "CCC binary does not exist: " + str(binary))
    require(os.access(str(binary), os.X_OK), "CCC binary is not executable")
    with tempfile.TemporaryDirectory(prefix="ccc-event-summary-") as temporary:
        root = Path(temporary).resolve(strict=True)
        prior_libraries = prior_metrics.build_all(root)
        binding_helper = binding_audit.build(root)
        home = root / "home"
        home.mkdir()
        environment = {
            "HOME": str(home), "PATH": "/usr/bin:/bin",
            "CODEX_THREAD_ID": "offline", "TMPDIR": str(root),
        }
        with mock.patch.dict(os.environ, environment, clear=True):
            setup = subprocess.run(
                [str(binary), "setup"], cwd=str(home), env=environment,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False,
            )
            require(setup.returncode == 0,
                    "CCC setup failed ({})\nstdout:\n{}\nstderr:\n{}".format(
                        setup.returncode, setup.stdout, setup.stderr))
            scripts = home / "Library/Application Support/CCC/wave/current/scripts"
            require(scripts.is_dir(), "Installed scripts directory missing: " + str(scripts))
            installed_usage_parity.verify_files(scripts)
            previous_path = list(sys.path)
            sys.path[:0] = [str(scripts / "wave"), str(scripts)]
            try:
                modules = {}
                for name in ("pulse", "cgo_peer", "response_decode", "native_metrics",
                             "perf_observe", "cgo_codex"):
                    modules[name] = importlib.import_module(name)
                run_checks(modules["response_decode"], modules["native_metrics"],
                           modules["perf_observe"], modules["cgo_codex"])
                installed_usage_parity.verify_runtime(modules["native_metrics"])
                installed_fork_numbers.verify(modules["native_metrics"])
                installed_reply_parity.verify(scripts, modules["native_metrics"])
                installed_route_parity.verify(scripts, modules["native_metrics"], build_frames)
                binding_audit.verify(binding_helper, modules["native_metrics"])
                for baseline, prior_library in prior_libraries:
                    binding_audit.verify_prior(binding_helper, modules["native_metrics"], prior_library, baseline.commit)
                    prior_metrics.run_checks(
                        prior_library, modules["response_decode"], modules["native_metrics"],
                        modules["cgo_codex"], build_frames, jsonl, require,
                        baseline=baseline,
                    )
            finally:
                sys.path[:] = previous_path
    return 0


if __name__ == "__main__":
    sys.exit(main())
