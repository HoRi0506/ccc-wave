"""Independently checked hints from optional native graph helpers."""

import re
import struct


# Alternatives have distinct tokens and no nested unbounded repetitions.
# Matching one LF-delimited line at a time stops at the first nonmatch without
# splitting, encoding or checking ASCII across an obviously ineligible file.
_PLAIN_LINE = re.compile(
    r"(?:[ \t]*(?:#[\t -~]*)?"
    r"|pass[ \t]*(?:#[\t -~]*)?"
    r"|_[a-zA-Z0-9_]+[ \t]*=[ \t]*(?:0|[1-9][0-9]{0,8})"
    r"[ \t]*(?:#[\t -~]*)?"
    r"|def _[a-zA-Z0-9_]+\(\): return (?:0|[1-9][0-9]{0,8})"
    r"[ \t]*(?:#[\t -~]*)?"
    r"|class _[a-zA-Z0-9_]+: pass[ \t]*(?:#[\t -~]*)?)(?:\n|\Z)"
)


def _native_call(name, data):
    """Missing, broken or incompatible optional helpers mean no native hint."""
    try:
        import native_metrics

        function = native_metrics._load().get(name)
        if function is None:
            return None
        return function(data, len(data))
    except Exception:
        # Optional acceleration must preserve the established Python behavior.
        return None


def plain_python(source):
    """Certify only the small ASCII grammar for which import analysis is empty."""
    if type(source) is not str or not 1 <= len(source) <= 81920:
        return False
    position = 0
    while position < len(source):
        match = _PLAIN_LINE.match(source, position)
        if match is None:
            return False
        position = match.end()
    # The independent grammar above also establishes ASCII and excludes NUL.
    result = _native_call("ccc_py_plain", source.encode("ascii"))
    return type(result) is int and result == 1


def eviction_count(allowed_count, available_bytes, weights):
    """Return a verified minimum prefix length, or None for Python fallback.

    Budgets already reserve the incoming row and the unchanged cache suffix.
    Only bounded batches are packed; the native result cannot authorize a
    nonminimal eviction, an out-of-range index or a budget violation.
    """
    if not 1 <= len(weights) <= 128:
        return None
    try:
        data = struct.pack(
            "<" + "Q" * (len(weights) + 2),
            allowed_count, available_bytes, *weights,
        )
    except (OverflowError, TypeError, ValueError, struct.error):
        return None
    result = _native_call("ccc_graph_evict", data)
    if type(result) is not int or not 0 <= result <= len(weights):
        return None

    remaining_bytes = sum(weights)
    for index in range(result):
        remaining_bytes -= weights[index]
    remaining_count = len(weights) - result
    if remaining_count > allowed_count or remaining_bytes > available_bytes:
        return None
    if (result and remaining_count + 1 <= allowed_count
            and remaining_bytes + weights[result - 1] <= available_bytes):
        return None
    return result
