"""CCC orchestrator decision support."""

try:
    from native_metrics import call, count
except ImportError:
    call = count = None

try:
    from native_metrics import _load
except ImportError:
    _load = None

_STATES = ("empty", "reused", "unknown_writes", "write_only", "uncached")
_DETAIL_FALLBACK = object()


def _native_detail(input_count, cached_count, written):
    """Use native counts when the optional export returns a valid detail."""
    if _load is None or count is None:
        return _DETAIL_FALLBACK
    try:
        functions = _load()
        function = functions.get("ccc_cache_detail") if functions is not None else None
        if function is None:
            return _DETAIL_FALLBACK
        input_arg = count(input_count)
        cached_arg = count(cached_count)
        written_arg = -2 if written is None else count(written)
        result = function(input_arg, cached_arg, written_arg)
        if type(result) is not function.restype:
            return _DETAIL_FALLBACK
        state, uncached, fresh = result.state, result.uncached, result.fresh
        if any(type(value) is not int for value in (state, uncached, fresh)):
            return _DETAIL_FALLBACK
        if (state, uncached, fresh) == (-1, -1, -1):
            return None
        if not (0 <= state < len(_STATES)
                and 0 <= cached_arg <= input_arg <= 10**12
                and 0 <= uncached <= input_arg
                and cached_arg + uncached == input_arg):
            return _DETAIL_FALLBACK
        if written is None:
            if fresh != -2:
                return _DETAIL_FALLBACK
        elif not (0 <= written_arg <= uncached and 0 <= fresh <= uncached
                  and fresh + written_arg == uncached):
            return _DETAIL_FALLBACK
        return {
            "state": _STATES[state],
            "uncached": uncached,
            "fresh": None if fresh == -2 else fresh,
        }
    except Exception:
        return _DETAIL_FALLBACK


def diagnose(row):
    """Validate cache counters and classify observed cache use."""
    if type(row) is not dict:
        return None

    input_count = row.get("input")
    cached_count = row.get("cached")
    written = row.get("written")
    detail = _native_detail(input_count, cached_count, written)
    if detail is not _DETAIL_FALLBACK:
        return detail
    if call is not None:
        try:
            native_state = call("ccc_cache", count(input_count), count(cached_count),
                                -2 if written is None else count(written))
            if type(native_state) is int:
                if native_state == -1:
                    return None
                if (0 <= native_state < len(_STATES)
                        and type(input_count) is int and type(cached_count) is int
                        and 0 <= cached_count <= input_count <= 10**12):
                    uncached = input_count - cached_count
                    if (written is None or (type(written) is int
                                            and 0 <= written <= uncached)):
                        return {
                            "state": _STATES[native_state],
                            "uncached": uncached,
                            "fresh": None if written is None else uncached - written,
                        }
        except Exception:
            pass
    if type(input_count) is not int or type(cached_count) is not int:
        return None
    if not 0 <= cached_count <= input_count <= 10**12:
        return None

    uncached = input_count - cached_count
    written = row.get("written")
    if written is not None:
        if type(written) is not int or not 0 <= written <= uncached:
            return None

    if input_count == 0:
        state = "empty"
    elif cached_count > 0:
        state = "reused"
    elif written is None:
        state = "unknown_writes"
    elif written > 0:
        state = "write_only"
    else:
        state = "uncached"

    return {
        "state": state,
        "uncached": uncached,
        "fresh": None if written is None else uncached - written,
    }
