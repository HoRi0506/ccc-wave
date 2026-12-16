"""CCC orchestrator decision support.

Aggregate per-call token usage rows into summary totals.
"""


def totals(rows):
    """Summarize (input_tokens, cached_tokens, output_tokens, cost_units) rows.

    Returns a dict with call count, token sums, cache hit percentage
    (rounded to 2 places, None when total input is zero) and summed cost
    units (None when any row lacks cost units). Raises ValueError on empty
    input. Rows are not modified.
    """
    if not rows:
        raise ValueError("rows must not be empty")
    inputs = sum(row[0] for row in rows)
    cached = sum(row[1] for row in rows)
    outputs = sum(row[2] for row in rows)
    costs = [row[3] for row in rows]
    hit = round(100 * cached / inputs, 2) if inputs else None
    units = None if any(cost is None for cost in costs) else sum(costs)
    return dict(
        calls=len(rows),
        inputs=inputs,
        cached=cached,
        outputs=outputs,
        hit=hit,
        units=units,
    )
