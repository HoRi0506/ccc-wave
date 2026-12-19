# CCC cache analysis
"""Cache usage summary helpers (Python 3.9 stdlib, optional native metrics)."""

import array
import struct

try:
    import native_metrics
except Exception:
    native_metrics = None


_MAX_COUNT = 10**12
_BATCH_SIZE = 256
_TRIPLE_STRUCT = struct.Struct('=qqq')


def _summary(total_input, total_cached, total_output):
    hit = None if total_input == 0 else total_cached / total_input
    return {
        "input": total_input,
        "cached": total_cached,
        "output": total_output,
        "hit": hit,
    }


def _python_totals(rows):
    total_input = 0
    total_cached = 0
    total_output = 0
    for total, cached, output in rows:
        total_input += total
        total_cached += cached
        total_output += output
    return total_input, total_cached, total_output


def _safe_row(total, cached, output):
    return (
        type(total) is int
        and type(cached) is int
        and type(output) is int
        and 0 <= cached <= total <= _MAX_COUNT
        and 0 <= output <= _MAX_COUNT
    )


def _triples_binding():
    """Find the optional export and own one buffer for this summary."""
    try:
        import ctypes
        functions = native_metrics._load()
        function = functions.get("ccc_cache_triples") if isinstance(functions, dict) else None
        if not callable(function) or ctypes.sizeof(ctypes.c_int64) != 8:
            return None
        return function, (ctypes.c_int64 * (_BATCH_SIZE * 3))()
    except Exception:
        return None


def _sum_triples(array, count, function):
    """Borrow packed triples synchronously, replaying rejected batches."""
    try:
        result = function(count, array)
        if type(result) is function.restype:
            values = (result.input, result.cached, result.output, result.written)
            if (
                all(type(value) is int and 0 <= value <= _MAX_COUNT
                    for value in values)
                and values[3] == 0
                and values[1] <= values[0]
            ):
                return values[:3]
    except Exception:
        pass
    total_input = total_cached = total_output = 0
    for offset in range(0, count * 3, 3):
        total_input += array[offset]
        total_cached += array[offset + 1]
        total_output += array[offset + 2]
    return total_input, total_cached, total_output


def _summarize_triples(rows, function, array):
    """Validate each source row once and reuse the owned triple buffer."""
    total_input = total_cached = total_output = 0
    count = 0
    batching = True
    pack_into = _TRIPLE_STRUCT.pack_into
    for total, cached, output in rows:
        if batching and _safe_row(total, cached, output):
            pack_into(array, count * _TRIPLE_STRUCT.size, total, cached, output)
            count += 1
            if count == _BATCH_SIZE:
                partial = _sum_triples(array, count, function)
                total_input += partial[0]
                total_cached += partial[1]
                total_output += partial[2]
                count = 0
            continue
        if count:
            partial = _sum_triples(array, count, function)
            total_input += partial[0]
            total_cached += partial[1]
            total_output += partial[2]
            count = 0
        total_input += total
        total_cached += cached
        total_output += output
        # Keep every later addition in source order after non-integer arithmetic.
        batching = batching and all(
            type(value) is int
            for value in (total_input, total_cached, total_output)
        )
    if count:
        partial = _sum_triples(array, count, function)
        total_input += partial[0]
        total_cached += partial[1]
        total_output += partial[2]
    return _summary(total_input, total_cached, total_output)


def _sum_batch(rows, adapter):
    """Sum encoded rows, replaying this batch in Python on native failure."""
    try:
        result = adapter(rows, (0, 2, 1))
        if (
            type(result) is tuple
            and len(result) == 3
            and all(type(value) is int and 0 <= value <= _MAX_COUNT
                    for value in result)
            and result[1] <= result[0]
        ):
            return result
    except Exception:
        pass
    total_input = 0
    total_cached = 0
    total_output = 0
    for total, output, cached, sentinel in rows:
        total_input += total
        total_cached += cached
        total_output += output
    return total_input, total_cached, total_output


def summarize(rows):
    """Summarize (total input including cache, cache reads, output) rows.

    Return summed ``input``, ``cached`` and ``output`` counts and ``hit``:
    cached / input, or None for zero input. Optional native metrics batches
    bounded exact integers; all other arithmetic retains Python semantics.
    """
    binding = _triples_binding()
    if binding is not None:
        return _summarize_triples(rows, *binding)
    try:
        adapter = native_metrics.sum_columns
    except Exception:
        adapter = None
    if not callable(adapter):
        return _summary(*_python_totals(rows))

    total_input = 0
    total_cached = 0
    total_output = 0
    batch = []
    batching = True
    for total, cached, output in rows:
        if batching and _safe_row(total, cached, output):
            batch.append((total, output, cached, -2))
            if len(batch) == _BATCH_SIZE:
                partial = _sum_batch(batch, adapter)
                total_input += partial[0]
                total_cached += partial[1]
                total_output += partial[2]
                batch = []
            continue
        if batch:
            partial = _sum_batch(batch, adapter)
            total_input += partial[0]
            total_cached += partial[1]
            total_output += partial[2]
            batch = []
        total_input += total
        total_cached += cached
        total_output += output
        # Once arithmetic produces non-integers, preserve per-row addition
        # order, including floating-point rounding and custom operations.
        batching = batching and all(
            type(value) is int
            for value in (total_input, total_cached, total_output)
        )
    if batch:
        partial = _sum_batch(batch, adapter)
        total_input += partial[0]
        total_cached += partial[1]
        total_output += partial[2]
    return _summary(total_input, total_cached, total_output)


def summarize_auto(rows):
    """Use Python rows directly, or native batches for packed int64 triples."""
    if type(rows) is not array.array or rows.typecode != "q" or rows.itemsize != 8:
        return _summary(*_python_totals(rows))
    if len(rows) % 3:
        raise ValueError("packed cache rows must contain complete triples")
    binding = _triples_binding() if len(rows) >= _BATCH_SIZE * 3 else None
    if binding is None:
        iterator = iter(rows)
        return _summary(*_python_totals(zip(iterator, iterator, iterator)))
    function, buffer = binding
    source = memoryview(rows).cast("B")
    target = memoryview(buffer).cast("B")
    totals = [0, 0, 0]
    for offset in range(0, len(rows), _BATCH_SIZE * 3):
        count = min(_BATCH_SIZE, (len(rows) - offset) // 3)
        size = count * _TRIPLE_STRUCT.size
        target[:size] = source[offset * 8:offset * 8 + size]
        partial = _sum_triples(buffer, count, function)
        for column in range(3):
            totals[column] += partial[column]
    return _summary(*totals)


def _count(value):
    """Return True when value is an exact nonnegative int (bool rejected)."""
    return type(value) is int and value >= 0


def valid(usage):
    """Return True when usage is a well-formed cache usage dict.

    ``usage`` must be a dict whose ``input``, ``cached`` and ``output`` keys
    hold exact nonnegative ints (bool is rejected). ``cache_write`` is
    optional; when present and not None it must pass the same check. The
    cache reads plus cache writes (missing or None counts as 0) must not
    exceed ``input``. Other keys are allowed and ignored.
    """
    if not isinstance(usage, dict):
        return False
    for key in ("input", "cached", "output"):
        if key not in usage or not _count(usage[key]):
            return False
    write = usage.get("cache_write")
    if write is not None and not _count(write):
        return False
    return usage["cached"] + (write or 0) <= usage["input"]
