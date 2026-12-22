"""Independently checked hints from optional native graph helpers."""

import re
import struct


# Alternatives have distinct tokens and no nested unbounded repetitions.
# Matching one LF-delimited line at a time stops at the first nonmatch without
# splitting, encoding or checking ASCII across an obviously ineligible file.
_PLAIN_INTEGER = r"(?:0|[1-9][0-9]{0,8})"
_PLAIN_LINE = re.compile(
    r"(?:pass"
    rf"|(?:_[a-zA-Z0-9_]+|[A-Z][A-Z0-9_]*)[ \t]*=[ \t]*{_PLAIN_INTEGER}"
    rf"|def _[a-zA-Z0-9_]+\(\): (?:pass|return {_PLAIN_INTEGER})"
    r"|class _[a-zA-Z0-9_]+: pass)?[ \t]*(?:#[\t -~]*)?(?:\n|\Z)"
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
        data = struct.pack(f"<{len(weights) + 2}Q",
                           allowed_count, available_bytes, *weights)
    except (OverflowError, TypeError, ValueError, struct.error):
        return None
    result = _native_call("ccc_graph_evict", data)
    if type(result) is not int or not 0 <= result <= len(weights):
        return None

    # Tiny drops subtract removed terms; larger drops sum the retained suffix.
    if result <= 2:
        remaining_bytes = (sum(weights) - (weights[0] if result else 0)
                           - (weights[1] if result == 2 else 0))
    elif isinstance(weights, list):
        remaining_bytes = sum(weights[result:])
    else:
        remaining_bytes = sum(weights[index] for index in range(result, len(weights)))
    remaining_count = len(weights) - result
    # Reject a prefix that is too short, or longer than the minimum.
    if (remaining_count > allowed_count or remaining_bytes > available_bytes
            or (result and remaining_count < allowed_count
                and remaining_bytes + weights[result - 1] <= available_bytes)):
        return None
    return result
