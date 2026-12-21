"""Offline transfer report restricted to pairs with equal cached token counts.

An equal cached count is only a control for cache effects. It does not prove
that the prompts were identical or that both arms were billed the same way.
Output holds counts and aggregates only, never pair IDs or raw rows.
"""

import json
import sys

import transfer_report

ARMS = ("baseline", "offered")
JSON_ERROR = "invalid JSON input"
ROWS_ERROR = "invalid rows"


def _classify(arms):
    """Return the outcome for one validated provider/pair group."""
    if any(arm not in arms for arm in ARMS):
        return "excluded"
    if any(arms[arm]["mode"] == "invalid" for arm in ARMS):
        return "excluded"
    if arms["baseline"]["cached"] != arms["offered"]["cached"]:
        return "mismatch"
    return "matched"


def _summarize(pairs):
    counts = {"matched": 0, "mismatch": 0, "excluded": 0}
    matched_rows = []
    for arms in pairs.values():
        outcome = _classify(arms)
        counts[outcome] += 1
        if outcome == "matched":
            matched_rows.extend(arms[arm] for arm in ARMS)
    aggregate = transfer_report.report(matched_rows) if matched_rows else None
    return {**counts, "aggregate": aggregate}


def report(rows):
    """Summarize cache-matched pairs per provider without mutating rows.

    Counts are pairs, not rows. ``aggregate`` is the complete transfer_report
    result for the provider's matched rows, or None when nothing matched.
    Raises ValueError with a fixed message when the rows are invalid.
    """
    try:
        transfer_report.report(rows)
    except (TypeError, ValueError):
        raise ValueError(ROWS_ERROR) from None

    providers = {}
    for row in rows:
        pairs = providers.setdefault(row["provider"], {})
        pairs.setdefault(row["pair"], {})[row["arm"]] = row
    return {
        "providers": {
            provider: _summarize(providers[provider])
            for provider in sorted(providers)
        }
    }


def _unique_object(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError(JSON_ERROR)
        result[key] = value
    return result


def _reject_constant(_value):
    raise ValueError(JSON_ERROR)


def parse_rows(data):
    """Decode UTF-8 JSON bytes, rejecting duplicate keys and NaN/Infinity."""
    try:
        return json.loads(
            data.decode("utf-8"),
            object_pairs_hook=_unique_object,
            parse_constant=_reject_constant,
        )
    except (ValueError, RecursionError):
        raise ValueError(JSON_ERROR) from None


def _fail(message):
    print(f"error: {message}", file=sys.stderr)
    return 2


def main():
    try:
        rows = parse_rows(sys.stdin.buffer.read())
    except ValueError:
        return _fail(JSON_ERROR)
    try:
        output = json.dumps(report(rows), sort_keys=True, allow_nan=False)
    except (ValueError, OverflowError):
        # Also covers integers too large to aggregate or serialize.
        return _fail(ROWS_ERROR)
    print(output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
