"""Installed reply parity checks for CCC (Python 3.9, safe under -O and -B).

Compares mirrored reply sources byte for byte and checks the installed native
ccc_reply_body and ccc_reply_diagnostic against an independent Python oracle.
Failure messages name the check and case index only, never payload contents.
"""

from pathlib import Path

SOURCE_DIR = Path(__file__).resolve().parents[2] / "wave" / "usage"
MIRRORED_FILES = ("reply_body.py", "response_decode.py")
BODY_FUNCTION = "ccc_reply_body"
DIAGNOSTIC_FUNCTION = "ccc_reply_diagnostic"
PASS_MESSAGE = "PASS: installed reply parity"
I64_MAX = (1 << 63) - 1
I64_MIN = -(1 << 63)
START_TAGS = (1, 2)
HEX_DIGITS = frozenset(b"0123456789abcdefABCDEF")
UUID_GROUPS = (8, 4, 4, 4, 12)
LOWER_HEX = b"0123456789abcdef0123456789abcdef"
UPPER_HEX = LOWER_HEX.upper()
MIXED_HEX = b"0123456789ABCDEF0123456789abcdef"
LOWER_UUID = b"01234567-89ab-cdef-0123-456789abcdef"
UPPER_UUID = LOWER_UUID.upper()


def _require(condition, message):
    if not condition:
        raise RuntimeError("installed reply parity: " + message)


def body_oracle(total, reasoning, messages):
    """Independent model of ccc_reply_body(total, reasoning, messages)."""
    if not 61 <= total <= 8189 or reasoning < 0 or messages < 0:
        return -1
    combined = reasoning + messages
    if combined > total:
        return -1  # also covers sums beyond the i64 maximum
    if combined < total:
        return 3
    if messages == 0:
        return 4
    return 0 if messages == 1 else 5


def _hex_run(chunk):
    return all(byte in HEX_DIGITS for byte in chunk)


def uuid_shape(uuid):
    """True for 32 ASCII hex digits or the 8-4-4-4-12 hyphenated form."""
    if len(uuid) == 32:
        return _hex_run(uuid)
    groups = uuid.split(b"-")
    return (tuple(len(group) for group in groups) == UUID_GROUPS
            and all(_hex_run(group) for group in groups))


def diagnostic_oracle(tags, uuid):
    """Independent model of ccc_reply_diagnostic; tags and uuid are bytes."""
    if not 1 <= len(tags) <= 8192 or any(tag > 7 for tag in tags):
        return -1
    if len(tags) < 3 or tuple(tags[:2]) != START_TAGS:
        return 1
    if tags[-1] == 4:
        return 2
    if tags[-1] != 3:
        return 1
    body = tags[2:-1]
    if any(tag not in (5, 6) for tag in body):
        return 3
    messages = body.count(6)
    if messages == 0:
        return 4
    if messages > 1:
        return 5
    if not uuid:
        return 6
    return 7 if uuid_shape(uuid) else -1


def body_cases():
    """Rows: total, reasoning, messages, expected."""
    return (
        (60, 59, 1, -1), (61, 60, 1, 0), (61, 59, 2, 5), (61, 61, 0, 4),
        (61, 60, 0, 3), (61, 61, 1, -1), (8189, 8188, 1, 0), (8189, 0, 8189, 5),
        (8189, 8189, 0, 4), (8189, 8188, 0, 3), (8190, 8189, 1, -1), (0, 0, 0, -1),
        (-1, 0, 0, -1), (I64_MIN, 0, 0, -1), (I64_MAX, 0, 0, -1), (100, 0, 0, 3),
        (100, -1, 101, -1), (100, 101, -1, -1), (100, I64_MIN, 0, -1),
        (8189, I64_MAX, 1, -1), (8189, 1, I64_MAX, -1), (8189, I64_MAX, I64_MAX, -1),
    )


def _framed(length):
    if length <= 3:
        return bytes([1, 2, 3][:length])
    return bytes([1, 2] + [5] * (length - 4) + [6, 3])


def diagnostic_cases():
    """Rows: tags, uuid, expected."""
    sized = ((0, -1), (1, 1), (2, 1), (3, 4), (63, 7), (64, 7), (8192, 7), (8193, -1))
    rows = [(_framed(length), LOWER_UUID, expected) for length, expected in sized]
    priority = (
        ([8], LOWER_UUID, -1), ([1, 2, 8], LOWER_UUID, -1), ([0, 9], b"", -1),
        ([1, 2, 255, 4], LOWER_UUID, -1), ([1, 2], LOWER_UUID, 1), ([1, 6], b"", 1),
        ([0, 2, 6, 3], LOWER_UUID, 1), ([1, 1, 6, 3], LOWER_UUID, 1),
        ([2, 1, 6, 3], LOWER_UUID, 1), ([1, 6, 3], LOWER_UUID, 1), ([2, 6, 3], LOWER_UUID, 1),
        ([0, 2, 4], LOWER_UUID, 1), ([1, 2, 4], LOWER_UUID, 2), ([1, 2, 7, 4], LOWER_UUID, 2),
        ([1, 2, 6, 5], LOWER_UUID, 1), ([1, 2, 6, 0], LOWER_UUID, 1),
        ([1, 2, 7, 6, 3], LOWER_UUID, 3), ([1, 2, 0, 6, 3], LOWER_UUID, 3),
        ([1, 2, 4, 6, 3], LOWER_UUID, 3), ([1, 2, 6, 3, 3], LOWER_UUID, 3),
        ([1, 2, 1, 6, 3], LOWER_UUID, 3), ([1, 2, 2, 6, 3], LOWER_UUID, 3),
        ([1, 2, 7, 6, 6, 3], LOWER_UUID, 3), ([1, 2, 3], b"", 4),
        ([1, 2, 5, 3], b"bad", 4), ([1, 2, 5, 5, 3], b"", 4), ([1, 2, 6, 6, 3], b"", 5),
        ([1, 2, 6, 5, 6, 3], b"bad", 5), ([1, 2, 6, 3], b"", 6), ([1, 2, 5, 6, 3], b"", 6),
    )
    rows.extend((bytes(tags), uuid, expected) for tags, uuid, expected in priority)
    single = bytes([1, 2, 5, 6, 5, 3])
    forms = (
        (LOWER_HEX, 7), (UPPER_HEX, 7), (MIXED_HEX, 7), (LOWER_UUID, 7), (UPPER_UUID, 7),
        (LOWER_HEX[:31], -1), (LOWER_HEX + b"0", -1), (b"g" + LOWER_HEX[1:], -1),
        (LOWER_HEX + b"0000", -1), (b"0123456-789ab-cdef-0123-456789abcdef", -1),
        (b"{" + LOWER_UUID + b"}", -1), (LOWER_HEX[:31] + bytes([255]), -1),
        (b" " + LOWER_HEX[1:], -1), (b"-" * 36, -1), (LOWER_UUID.replace(b"-", b"_"), -1),
        (b"0123456789abcdef-123456789abcdef", -1), (LOWER_UUID + b" ", -1),
        (b"urn:uuid:" + LOWER_UUID, -1),
    )
    rows.extend((single, uuid, expected) for uuid, expected in forms)
    return tuple(rows)


def verify_files(scripts):
    installed = Path(scripts) / "wave"
    for name in MIRRORED_FILES:
        source = SOURCE_DIR / name
        target = installed / name
        _require(source.is_file(), "missing source file: " + name)
        _require(target.is_file(), "missing installed file: " + name)
        _require(source.read_bytes() == target.read_bytes(),
                 "installed file differs from source: " + name)


def _native(native_metrics):
    loaded = native_metrics._load()
    _require(isinstance(loaded, dict), "native metrics did not load a dictionary")
    functions = {}
    for name in (BODY_FUNCTION, DIAGNOSTIC_FUNCTION):
        function = loaded.get(name)
        _require(function is not None, "native function missing: " + name)
        _require(callable(function), "native function not callable: " + name)
        functions[name] = function
    return functions


def _check(name, index, function, arguments, oracle_value, expected):
    _require(oracle_value == expected, "{} oracle disagrees at case {}".format(name, index))
    try:
        result = function(*arguments)
    except Exception as error:
        raise RuntimeError("installed reply parity: {} case {} raised {}".format(
            name, index, type(error).__name__)) from None
    _require(type(result) is int, "{} case {} returned a non-int result".format(name, index))
    _require(result == expected, "{} mismatch at case {}".format(name, index))


def verify_runtime(native_metrics):
    functions = _native(native_metrics)
    body = functions[BODY_FUNCTION]
    for index, (total, reasoning, messages, expected) in enumerate(body_cases()):
        _check(BODY_FUNCTION, index, body, (total, reasoning, messages),
               body_oracle(total, reasoning, messages), expected)
    diagnostic = functions[DIAGNOSTIC_FUNCTION]
    for index, (tags, uuid, expected) in enumerate(diagnostic_cases()):
        _check(DIAGNOSTIC_FUNCTION, index, diagnostic, (tags, len(tags), uuid, len(uuid)),
               diagnostic_oracle(tags, uuid), expected)


def verify(scripts, native_metrics):
    verify_files(scripts)
    verify_runtime(native_metrics)
    print(PASS_MESSAGE)
