"""CCC orchestrator decision support."""

try:
    from . import native_metrics
except Exception:
    try:
        import native_metrics
    except Exception:
        native_metrics = None

PROVIDERS = ("codex", "claude")
LIMIT = 10 ** 12


def _is_count(value):
    return type(value) is int and 0 <= value <= LIMIT


def _valid_slot(slot):
    if type(slot) is not list or len(slot) != 3:
        return False
    total, cached = slot[0], slot[1]
    return _is_count(total) and _is_count(cached) and cached <= total


def _summarize_python(slots):
    total_input = 0
    total_cached = 0
    called = False
    for slot in slots:
        if slot is None:
            continue
        if not _valid_slot(slot):
            return None
        called = True
        total_input += slot[0]
        total_cached += slot[1]
    if not called:
        return None
    percent = round(100 * total_cached / total_input, 2) if total_input else None
    return dict(input=total_input, cached=total_cached, percent=percent)


def _native_totals(slots):
    if native_metrics is None or native_metrics.available() is not True:
        return None
    native_rows = []
    for slot in slots:
        if slot is None:
            continue
        if type(slot) is not list or len(slot) != 3:
            return None
        total, cached = slot[0], slot[1]
        if type(total) is int and type(cached) is int and cached > total:
            return None
        native_rows.append((
            native_metrics.count(total), -1, native_metrics.count(cached), -2
        ))
    if not native_rows:
        return None
    result = native_metrics.sum_columns(native_rows, (0, 2))
    if type(result) is not tuple or len(result) != 2:
        return None
    total_input, total_cached = result
    if not _is_count(total_input) or not _is_count(total_cached):
        return None
    if total_cached > total_input:
        return None
    return result


def _summarize(slots):
    try:
        totals = _native_totals(slots)
    except Exception:
        totals = None
    if totals is None:
        return _summarize_python(slots)
    total_input, total_cached = totals
    percent = round(100 * total_cached / total_input, 2) if total_input else None
    return dict(input=total_input, cached=total_cached, percent=percent)


def cache_report(rows):
    """Total cache usage per provider from per-revision [codex, claude] summaries.

    Each slot is None (no calls) or [input, cached, saving]; saving is ignored.
    A provider is None when it has no calls or any malformed slot; a malformed
    outer or summary structure makes both providers None.
    """
    empty = {name: None for name in PROVIDERS}
    if type(rows) is not list:
        return empty
    for summary in rows:
        if type(summary) is not list or len(summary) != len(PROVIDERS):
            return empty
    return {
        name: _summarize([summary[index] for summary in rows])
        for index, name in enumerate(PROVIDERS)
    }
