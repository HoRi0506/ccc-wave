"""Summarize local storage without retaining filenames."""

from typing import Dict, Iterable, Tuple


def summarize(rows: Iterable[Tuple[str, int, int]]) -> Dict[str, Tuple[int, int, int]]:
    """Return category -> (file count, logical sum, allocated sum).

    Consumes ``rows`` exactly once, so one-pass iterables such as generators
    are supported. Duplicate rows are counted individually.
    """
    totals: Dict[str, Tuple[int, int, int]] = {}
    for category, logical, allocated in rows:
        count, logical_sum, allocated_sum = totals.get(category, (0, 0, 0))
        totals[category] = (count + 1, logical_sum + logical, allocated_sum + allocated)
    return totals
