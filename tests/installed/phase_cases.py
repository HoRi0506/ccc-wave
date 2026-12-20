"""Offline phase routing and long rejection checks (Python 3.9).

After review, host validation must run against the installed release build
and in CI. Execution results are unknown until those runs complete.
"""

import copy


REQUIRED_FUNCTIONS = (
    "ccc_turn_index", "ccc_reply_diagnostic", "ccc_message_phase",
    "ccc_phase_drop_mask", "ccc_phase_indices", "ccc_phase_keep",
    "ccc_reply_boundary",
)
PHASE_FUNCTIONS = (
    "ccc_message_phase", "ccc_phase_drop_mask", "ccc_phase_indices", "ccc_phase_keep",
)
REPLY_FUNCTIONS = ("ccc_reply_diagnostic", "ccc_reply_boundary")


def check_deltas(calls, before, names, selected, label, require):
    if calls is not None:
        for name in names:
            wanted = int(name == selected)
            actual = calls[name] - before[name]
            require(actual == wanted, "{}: expected {} delta {}, got {}".format(
                label, name, wanted, actual
            ))


def mix_tools(frames):
    for index in range(3, len(frames) - 1, 2):
        frame = frames[index]
        if (frame.get("type") == "item.completed"
                and frame.get("item", {}).get("type") == "reasoning"):
            frames[index] = {
                "type": "item.completed",
                "item": {
                    "type": "command_execution",
                    "id": "tool_{}".format(index),
                    "command": "printf tool",
                    "aggregated_output": "tool",
                    "exit_code": 0,
                    "status": "completed",
                },
            }


def check_selection(mode, response_decode, cgo_codex, calls, build_frames, require):
    cases = (
        ("short", 16, 8, 1, "ccc_message_phase"),
        ("sparse", 1024, 64, 1, "ccc_phase_indices"),
        ("dense", 1024, 511, 2, "ccc_phase_keep"),
    )
    for case, length, count, step, selected in cases:
        commentary = {2 + offset * step for offset in range(count - 1)}
        messages = [(index, "commentary") for index in sorted(commentary)]
        messages.append((length - 2, "final_answer"))
        frames = build_frames(length, messages)
        mix_tools(frames)
        original = tuple(frames)
        snapshot = copy.deepcopy(frames)
        wanted = [index for index in range(length) if index not in commentary]
        positions = {id(frame): index for index, frame in enumerate(original)}
        before = dict(calls) if calls is not None else None
        label = "{}: {} phase chain, {} messages in {} frames".format(
            mode, case, count, length
        )
        with response_decode.scope():
            actual = response_decode.select_messages(frames, cgo_codex._final_only)
        require(isinstance(actual, list), label + ": result is not a list")
        require(len(frames) == len(original) and all(
            left is right for left, right in zip(frames, original)
        ), label + ": input frame identities or order changed")
        require(frames == snapshot, label + ": input frame contents changed")
        require(actual is not frames, label + ": result reused the input list")
        got = [positions.get(id(frame)) for frame in actual]
        require(got == wanted, "{}: expected indices {!r}, got {!r}".format(
            label, wanted, got
        ))
        check_deltas(calls, before, PHASE_FUNCTIONS, selected, label, require)


def check_rejection(mode, response_decode, cgo_codex, calls, build_frames,
                    jsonl, require):
    frames = build_frames(1024, ())
    frames[-1] = {"type": "turn.failed"}
    before = dict(calls) if calls is not None else None
    label = "{}: turn.failed with 1024 frames".format(mode)
    with response_decode.scope():
        try:
            cgo_codex.parse(jsonl(frames))
        except cgo_codex.CodexResponseError as error:
            actual = cgo_codex.failure_code(error)
            require(actual == "codex.turn_failed", "{}: expected {!r}, got {!r}".format(
                label, "codex.turn_failed", actual
            ))
        else:
            raise RuntimeError(label + ": rejected reply unexpectedly parsed")
    check_deltas(calls, before, REPLY_FUNCTIONS, "ccc_reply_boundary", label, require)


def run_checks(mode, response_decode, cgo_codex, calls, build_frames, jsonl, require):
    check_selection(mode, response_decode, cgo_codex, calls, build_frames, require)
    check_rejection(
        mode, response_decode, cgo_codex, calls, build_frames, jsonl, require,
    )
