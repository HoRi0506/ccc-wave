"""Check installed native routes without replacing their implementations."""

from pathlib import Path
from unittest import mock

import installed_jsonl_parity


SOURCE = Path(__file__).resolve().parents[2] / "wave/usage/turn_positions.py"
TARGETS = (
    "ccc_turn_positions", "ccc_turn_index", "ccc_phase_keep", "ccc_message_phase",
)


def _require(condition, message):
    if not condition:
        raise RuntimeError("Installed route parity: " + message)


def _spy(name, function, calls):
    _require(hasattr(function, "argtypes") and hasattr(function, "restype"),
             "native signature missing: " + name)

    def wrapper(*args, **kwargs):
        calls[name] += 1
        return function(*args, **kwargs)

    wrapper.argtypes = function.argtypes
    wrapper.restype = function.restype
    return wrapper


def _observed(original):
    mapping = dict(original)
    calls = dict.fromkeys(TARGETS, 0)
    for name in TARGETS:
        if name in original:
            mapping[name] = _spy(name, original[name], calls)
    return mapping, calls


def _check_calls(calls, selected, label):
    for name in TARGETS:
        _require(calls[name] == int(name == selected),
                 "{}: unexpected call count for {}: {}".format(label, name, calls[name]))


def _check_frames(frames, snapshot, actual, wanted, label):
    _require(type(frames) is list and len(frames) == len(snapshot) and all(
        left is right for left, right in zip(frames, snapshot)
    ), label + ": input identities or order changed")
    _require(type(actual) is list, label + ": result must be a list")
    _require(len(actual) == len(wanted) and all(
        left is right for left, right in zip(actual, wanted)
    ), label + ": result identities or order differ")


def _turn_checks(event_summary, native_metrics, original, current):
    for length in (1023, 1024, 8192):
        for count in (2, 3, 4):
            positions = {length * index // (count + 1) for index in range(1, count + 1)}
            frames = [
                {"type": "turn.completed" if index in positions else "other"}
                for index in range(length)
            ]
            snapshot = list(frames)
            wanted = [frames[index] for index in sorted(positions)]
            mapping, calls = _observed(original)
            with mock.patch.object(native_metrics, "_functions", mapping):
                actual = event_summary._native_turns(frames)
            label = "turns length {} count {}".format(length, count)
            _check_frames(frames, snapshot, actual, wanted, label)
            selected = "ccc_turn_positions" if current and length >= 1024 else "ccc_turn_index"
            _check_calls(calls, selected, label)


def _phase_checks(message_phase, native_metrics, original, build_frames):
    messages = [(2 + 5 * index, "commentary") for index in range(255)]
    messages += [(1278, "final_answer")]
    dropped = {index for index, phase in messages if phase == "commentary"}
    for unsupported in (False, True):
        frames = build_frames(1280, messages)
        _require(type(frames) is list and len(frames) == 1280,
                 "build_frames must return an exact list of 1280 frames")
        snapshot = list(frames)
        wanted = [frame for index, frame in enumerate(frames) if index not in dropped]
        mapping, calls = _observed(original)
        if unsupported:
            del mapping["ccc_phase_keep"]
        label = "phase fallback" if unsupported else "phase keep"

        def legacy(*args, **kwargs):
            raise RuntimeError("Installed route parity: " + label + ": legacy was invoked")

        with mock.patch.object(native_metrics, "_functions", mapping):
            actual = message_phase.select_messages(frames, legacy)
        _check_frames(frames, snapshot, actual, wanted, label)
        selected = "ccc_message_phase" if unsupported else "ccc_phase_keep"
        _check_calls(calls, selected, label)


def verify(scripts, native_metrics, build_frames, functions=None, label="current"):
    """Use the installed flat modules with current or explicitly supplied bindings."""
    current = functions is None
    if current:
        try:
            matches = (Path(scripts) / "wave/turn_positions.py").read_bytes() == SOURCE.read_bytes()
        except OSError as error:
            raise RuntimeError("Installed route parity: turn_positions source unavailable") from error
        _require(matches, "installed turn_positions source differs")
    import event_summary
    import message_phase

    loaded = native_metrics._load() if current else functions
    _require(isinstance(loaded, dict), "native bindings must be a dictionary")
    original = dict(loaded)
    _require(("ccc_turn_positions" in original) == current,
             "unexpected ccc_turn_positions availability")
    required = TARGETS if current else TARGETS[1:]
    for name in required:
        _require(callable(original.get(name)), "required native function missing: " + name)
    _turn_checks(event_summary, native_metrics, original, current)
    _phase_checks(message_phase, native_metrics, original, build_frames)
    installed_jsonl_parity.verify(native_metrics, dict(original), label)
    print("PASS: installed route parity " + label)
