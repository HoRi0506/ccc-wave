"""Check installed native JSONL line ends against splitlines decoding."""

from importlib import import_module
import json
from unittest import mock


EXPORT = "ccc_jsonl_ends"
SIZE = 32768
ROWS = (b'{"turn": 1, "kind": "a"}', b'{"turn": 2, "items": [1, 2, 3]}')
BAD_ROW = b'{"turn": }'


def _require(condition, message):
    if not condition:
        raise RuntimeError("Installed jsonl parity: " + message)


def _jsonl(rows, size, separator=b"\n", terminated=True):
    head = separator.join(rows)
    tail = separator if terminated else b""
    padding = size - len(head) - len(tail)
    _require(padding >= 0, "row data exceeds requested size")
    raw = head + b" " * padding + tail
    _require(len(raw) == size, "built JSONL has wrong size")
    return raw


def _cases():
    one = ROWS[0]
    return (
        ("one row LF", _jsonl((one,), SIZE), True, False),
        ("one row open", _jsonl((one,), SIZE, terminated=False), True, False),
        ("two rows LF", _jsonl(ROWS, SIZE), True, False),
        ("two rows open", _jsonl(ROWS, SIZE, terminated=False), True, False),
        ("size 32767", _jsonl(ROWS, SIZE - 1), False, False),
        ("CRLF", _jsonl(ROWS, SIZE, b"\r\n"), False, False),
        ("second row error LF", _jsonl((one, BAD_ROW), SIZE), True, True),
        ("second row error open", _jsonl((one, BAD_ROW), SIZE, terminated=False), True, True),
    )


def _spy(native, events):
    def spy(*args, **kwargs):
        events.append(("native",))
        return native(*args, **kwargs)

    spy.argtypes = native.argtypes
    spy.restype = native.restype
    return spy


def _observe(response_decode, jsonl_lines, native_metrics, functions, raw, keep):
    events = []
    mapping = dict(functions)
    if keep:
        mapping[EXPORT] = _spy(functions[EXPORT], events)
    else:
        del mapping[EXPORT]
    original_ends = jsonl_lines.decode_ends

    def decode_ends(*args, **kwargs):
        events.append(("decode_ends",))
        return original_ends(*args, **kwargs)

    def decoder(line):
        events.append(("decoder", line))
        return json.loads(line)

    with mock.patch.object(native_metrics, "_functions", mapping), \
            mock.patch.object(jsonl_lines, "decode_ends", decode_ends):
        with response_decode.scope():
            try:
                result = response_decode.decode(raw, decoder, lines=True)
            except json.JSONDecodeError as error:
                return events, None, error
    return events, result, None


def _expected(raw):
    events = []
    result = []
    try:
        for line in raw.splitlines():
            events.append(("decoder", line))
            result.append(json.loads(line))
    except json.JSONDecodeError as error:
        return events, None, error
    return events, result, None


def _error_key(error):
    if error is None:
        return None
    return (type(error), error.msg, error.doc, error.pos, error.lineno, error.colno)


def _check(observed, raw, native_used, failing, label):
    events, result, error = observed
    wanted_events, wanted_result, wanted_error = _expected(raw)
    _require((wanted_error is not None) == failing, label + ": unexpected reference outcome")
    _require((error is not None) == failing, label + ": unexpected decode outcome")
    prefix = [("native",), ("decode_ends",)] if native_used else []
    _require(events == prefix + wanted_events, label + ": call order or count differs")
    _require(_error_key(error) == _error_key(wanted_error), label + ": decode error differs")
    _require(type(result) is type(wanted_result) and result == wanted_result,
             label + ": decoded rows differ")


def _modules():
    response_decode = import_module("response_decode")
    _require(callable(getattr(response_decode, "scope", None))
             and callable(getattr(response_decode, "decode", None)),
             "response_decode scope/decode unavailable")
    jsonl_lines = getattr(response_decode, "_jsonl_lines", None)
    _require(jsonl_lines is not None and callable(getattr(jsonl_lines, "decode_ends", None)),
             "response_decode._jsonl_lines.decode_ends unavailable")
    _require(getattr(jsonl_lines, "EXPORT", None) == EXPORT, "jsonl_lines export name differs")
    _require(getattr(jsonl_lines, "MIN_SIZE", None) == SIZE, "jsonl_lines minimum size differs")
    return response_decode, jsonl_lines


def verify(native_metrics, functions, label):
    """Compare native and splitlines JSONL decoding through installed modules."""
    _require(type(functions) is dict, "native bindings must be a dictionary")
    native = functions.get(EXPORT)
    _require(callable(native), "required native function missing: " + EXPORT)
    _require(hasattr(native, "argtypes") and hasattr(native, "restype"),
             "native signature missing: " + EXPORT)
    snapshot = dict(functions)
    response_decode, jsonl_lines = _modules()
    for name, raw, native_used, failing in _cases():
        for keep in (True, False):
            label_case = "{} ({})".format(name, "export" if keep else "export removed")
            observed = _observe(response_decode, jsonl_lines, native_metrics, functions, raw, keep)
            _check(observed, raw, native_used and keep, failing, label_case)
    _require(set(functions) == set(snapshot) and all(
        functions[key] is value for key, value in snapshot.items()
    ), "native bindings were modified")
    print("PASS: installed jsonl parity " + label)
