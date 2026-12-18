"""CCC orchestrator decision support."""

from types import ModuleType

try:
    from . import native_metrics
except Exception:
    try:
        import native_metrics
    except Exception:
        native_metrics = None

PROVIDERS = ("codex", "claude")
LIMIT = 10 ** 12
_CHUNK_SIZE = 256


class _ProviderSlots:
    """Repeatable provider access without copying slots from the original rows."""

    def __init__(self, rows, index):
        self.rows = rows
        self.index = index

    def __iter__(self):
        for summary in self.rows:
            yield summary[self.index]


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


def _sum_chunk(rows, totals):
    result = native_metrics.sum_columns(rows, (0, 2))
    if type(result) is not tuple or len(result) != 2:
        return None
    total_input, total_cached = result
    if not _is_count(total_input) or not _is_count(total_cached):
        return None
    if total_cached > total_input:
        return None
    combined = (totals[0] + total_input, totals[1] + total_cached)
    if not all(_is_count(value) for value in combined):
        return None
    return combined


def _native_totals(slots):
    if native_metrics is None or native_metrics.available() is not True:
        return None
    native_rows = []
    totals = (0, 0)
    called = False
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
        called = True
        if len(native_rows) == _CHUNK_SIZE:
            totals = _sum_chunk(native_rows, totals)
            if totals is None:
                return None
            native_rows = []
    if native_rows:
        totals = _sum_chunk(native_rows, totals)
    return totals if called else None


def _percent(total, cached):
    if _is_count(total) and total > 0 and _is_count(cached) and cached <= total:
        try:
            scaled = native_metrics.call("ccc_hit", total, cached, 2)
        except Exception:
            scaled = None
        if type(scaled) is int and 0 <= scaled <= 10000:
            return scaled / 100
    return round(100 * cached / total, 2) if total else None


def _summarize(slots):
    try:
        totals = _native_totals(slots)
    except Exception:
        totals = None
    if totals is None:
        return _summarize_python(slots)
    total_input, total_cached = totals
    percent = _percent(total_input, total_cached)
    return dict(input=total_input, cached=total_cached, percent=percent)


def _report_pairs(rows):
    batch = getattr(native_metrics, "_batch_counts", None)
    if not isinstance(batch, ModuleType):
        return None
    functions = native_metrics._load()
    if type(functions) is not dict or "ccc_report_pairs" not in functions:
        return None
    values = batch.report_pairs(rows, functions, LIMIT)
    if values is None:
        return None
    report = {}
    for index, name in enumerate(PROVIDERS):
        total, cached = values[index * 2], values[index * 2 + 1]
        if total == -1:
            report[name] = None
        else:
            percent = _percent(total, cached)
            report[name] = dict(input=total, cached=cached, percent=percent)
    return report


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
    if len(rows) >= _CHUNK_SIZE:
        try:
            report = _report_pairs(rows)
        except Exception:
            report = None
        if report is not None:
            return report
    return {
        name: _summarize(_ProviderSlots(rows, index))
        for index, name in enumerate(PROVIDERS)
    }
