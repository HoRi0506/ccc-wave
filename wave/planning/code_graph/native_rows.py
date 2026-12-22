"""Bounded graph-row encoding and independently checked native acceleration."""
import logging
import struct

_LIMIT = 1048576
_LOG = logging.getLogger(__name__)


def _oracle(data):
    """Interpret the complete wire format; malformed messages return -1."""
    if type(data) is not bytes or not 3 <= len(data) <= _LIMIT:
        return -1
    mode, count, argument = data[:3]
    if not 1 <= count <= 12:
        return -1
    if mode == 0:
        if argument > 12 or len(data) != 3 + 32 * (count + argument):
            return -1
        keys = [data[start:start + 32] for start in range(3, len(data), 32)]
        current, previous = keys[:count], keys[count:]
        current_set, previous_set = set(current), set(previous)
        if len(current_set) != count or len(previous_set) != argument:
            return -1
        reuse = sum(1 << index for index, key in enumerate(current) if key in previous_set)
        return reuse | ((1 << 12) if current_set != previous_set else 0)
    if mode != 1 or argument >= count:
        return -1
    cursor, lists = 3, []
    for _ in range(count + 1):
        if len(data) - cursor < 4:
            return -1
        length = int.from_bytes(data[cursor:cursor + 4], "little")
        cursor += 4
        if length > (len(data) - cursor) // 32:
            return -1
        stop = cursor + 32 * length
        lists.append({data[start:start + 32] for start in range(cursor, stop, 32)})
        cursor = stop
    if cursor != len(data):
        return -1
    refs = lists[0]
    return sum(1 << index for index, keys in enumerate(lists[1:])
               if index != argument and refs & keys)


def _evaluate(data):
    expected = _oracle(data)
    if expected < 0:
        _LOG.debug("Native graph rows skipped (invalid or oversized payload)")
        return expected
    try:
        import native_metrics

        bindings = native_metrics._load()
        function = bindings.get("ccc_graph_rows") if isinstance(bindings, dict) else None
        if function is None:
            _LOG.debug("Native graph rows unavailable (missing binding)")
            return expected
        actual = function(data, len(data))
        if type(actual) is not int or actual != expected:
            _LOG.debug("Native graph rows ignored (result type or oracle mismatch)")
            return expected
        return actual
    except Exception as exc:
        _LOG.debug("Native graph rows unavailable (%s)", type(exc).__name__)
        return expected


def decision(current, previous):
    """Return current-position reuse bits and whether the snapshot must change."""
    current, previous = list(current), list(previous)
    if not 1 <= len(current) <= 12 or len(previous) > 12:
        raise ValueError("invalid graph cache key counts")
    data = bytes((0, len(current), len(previous)))
    data += b"".join(bytes.fromhex(key) for key in current + previous)
    result = _evaluate(data)
    if result < 0:
        raise ValueError("invalid graph cache keys")
    return result & 0xfff, bool(result & (1 << 12))


def _pack_lists(lists, budget):
    """Check the complete size before allocating any encoded list contents."""
    size = sum(4 + 32 * len(values) for values in lists)
    if size > budget:
        return None
    parts = []
    for values in lists:
        parts.append(struct.pack("<I", len(values)))
        for value in values:
            key = bytes.fromhex(value)
            if len(key) != 32:
                raise ValueError("invalid graph row digest")
            parts.append(key)
    return b"".join(parts)


def dependencies(rows):
    """Return dependency masks, sharing the bounded owner encoding across rows."""
    if not 1 <= len(rows) <= 12:
        raise ValueError("invalid graph row count")
    owners = [row["keys"] for row in rows]
    owner_sets = [set(keys) for keys in owners]
    packed_owners = _pack_lists(owners, _LIMIT - 7)
    if packed_owners is None:
        _LOG.debug("Native graph rows skipped (owners exceed payload limit)")
    masks = []
    for index, row in enumerate(rows):
        mask = None
        if packed_owners is not None:
            packed_refs = _pack_lists([row["refs"]], _LIMIT - 3 - len(packed_owners))
            if packed_refs is None:
                _LOG.debug("Native graph rows skipped (references exceed payload limit)")
            else:
                data = bytes((1, len(rows), index)) + packed_refs + packed_owners
                mask = _evaluate(data)
        if mask is None or mask < 0:
            refs = set(row["refs"])
            mask = sum(1 << other for other, keys in enumerate(owner_sets)
                       if other != index and refs & keys)
        masks.append(mask)
    return masks
