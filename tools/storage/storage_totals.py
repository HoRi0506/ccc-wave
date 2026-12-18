"""Summarize local storage without retaining filenames."""

from typing import Dict, Iterable, List, Tuple

try:
    import native_metrics
except Exception:
    native_metrics = None


_MAX_COUNT = 10**12
_BATCH_SIZE = 256


def _sum_batch(rows: List[Tuple[int, int, int, int]]) -> Tuple[int, int]:
    if native_metrics is not None:
        try:
            result = native_metrics.sum_columns(rows, (0, 1))
            if (
                type(result) is tuple
                and len(result) == 2
                and all(type(value) is int and 0 <= value <= _MAX_COUNT for value in result)
            ):
                return result
        except Exception:
            pass
    logical_sum = allocated_sum = 0
    for logical, allocated, _, _ in rows:
        logical_sum += logical
        allocated_sum += allocated
    return logical_sum, allocated_sum


def _flush(
    totals: Dict[str, Tuple[int, int, int]],
    batches: Dict[str, List[Tuple[int, int, int, int]]],
) -> None:
    for category, rows in batches.items():
        logical, allocated = _sum_batch(rows)
        count, logical_sum, allocated_sum = totals.get(category, (0, 0, 0))
        totals[category] = (count + len(rows), logical_sum + logical, allocated_sum + allocated)
    batches.clear()


def summarize(rows: Iterable[Tuple[str, int, int]]) -> Dict[str, Tuple[int, int, int]]:
    """Return category -> (file count, logical sum, allocated sum).

    Consumes ``rows`` exactly once, so one-pass iterables such as generators
    are supported. Duplicate rows are counted individually. Native aggregation
    is optional, with at most 256 rows buffered across all categories.
    Non-integer running totals retain the original per-row arithmetic.
    """
    totals: Dict[str, Tuple[int, int, int]] = {}
    batches: Dict[str, List[Tuple[int, int, int, int]]] = {}
    buffered = 0
    for category, logical, allocated in rows:
        current = totals.get(category, (0, 0, 0))
        if (
            type(logical) is int
            and type(allocated) is int
            and 0 <= logical <= _MAX_COUNT
            and 0 <= allocated <= _MAX_COUNT
            and type(current[1]) is int
            and type(current[2]) is int
        ):
            batches.setdefault(category, []).append((logical, allocated, -1, -2))
            buffered += 1
            if buffered == _BATCH_SIZE:
                _flush(totals, batches)
                buffered = 0
        else:
            _flush(totals, batches)
            buffered = 0
            count, logical_sum, allocated_sum = totals.get(category, (0, 0, 0))
            totals[category] = (count + 1, logical_sum + logical, allocated_sum + allocated)
    _flush(totals, batches)
    return totals
