"""CCC orchestrator decision support."""

try:
    from native_metrics import call, count
except ImportError:
    call = count = None


def diagnose(row):
    """Validate cache counters and classify observed cache use."""
    if type(row) is not dict:
        return None

    input_count = row.get("input")
    cached_count = row.get("cached")
    if call is not None:
        written = row.get("written")
        native_state = call("ccc_cache", count(input_count), count(cached_count),
                            -2 if written is None else count(written))
        if native_state is not None:
            if native_state == -1:
                return None
            uncached = input_count - cached_count
            return {
                "state": ("empty", "reused", "unknown_writes", "write_only",
                          "uncached")[native_state],
                "uncached": uncached,
                "fresh": None if written is None else uncached - written,
            }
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
