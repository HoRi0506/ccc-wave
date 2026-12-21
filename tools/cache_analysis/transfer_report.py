"""Summarize controlled, paired measurements using only the standard library.

report(rows) accepts a list of dictionaries with exactly these required fields:
  pair: opaque, nonempty string; provider: codex or claude;
  arm: baseline or offered; mode: full, delta, mixed, or invalid;
  input, cached, output: nonnegative integers, with cached <= input;
  cost: nonnegative integer in units of 1e-7 USD, or None.
Booleans are not integers here. Baselines must use full mode. Each
(provider, pair) permits at most one measurement per arm.

The result is {"providers": {"codex": summary, "claude": summary}}.
Each summary contains offered_count, delta_use_count/fraction (delta + mixed),
full_fallback_count/fraction, invalid_count/fraction, unpaired_count,
paired_count, paired_totals, and savings. Offered fractions use all offered
measurements as their denominator; an empty denominator produces None.
Unpaired counts groups missing an arm. Complete pairs with an invalid offered
arm are excluded from paired_count and paired_totals, but are not unpaired.
Paired totals have baseline/offered dictionaries containing input, cached,
output, total (input + output), and cost. Empty count totals are zero.
Both cost totals are None if there are no eligible pairs or any eligible
measurement has unknown cost. Ineligible measurements do not affect cost.
Savings contains total, output, and cost fractions: 1 - offered / baseline.
Negative savings indicate an increase. Zero or unknown baselines yield None.
Identifiers are never returned or included in validation errors.

CLI: python3 -B transfer_report.py < measurements.json
Success writes one JSON summary. Malformed input writes a fixed error to
stderr and exits with status 2. Duplicate JSON keys are rejected.
Cost is an API estimate, not a billing reconciliation. Real trials are noisy;
these descriptive paired summaries do not establish statistical significance.
"""

import json
import sys


_FIELDS = frozenset((
    "pair", "provider", "arm", "mode", "input", "cached", "output", "cost",
))
_PROVIDERS = ("codex", "claude")
_ERROR = "Invalid measurements."


def _validate(row):
    if type(row) is not dict or row.keys() != _FIELDS:
        raise ValueError(_ERROR)
    if type(row["pair"]) is not str or not row["pair"]:
        raise ValueError(_ERROR)
    for field, allowed in (
        ("provider", _PROVIDERS),
        ("arm", ("baseline", "offered")),
        ("mode", ("full", "delta", "mixed", "invalid")),
    ):
        if type(row[field]) is not str or row[field] not in allowed:
            raise ValueError(_ERROR)
    if row["arm"] == "baseline" and row["mode"] != "full":
        raise ValueError(_ERROR)
    for field in ("input", "cached", "output"):
        if type(row[field]) is not int or row[field] < 0:
            raise ValueError(_ERROR)
    if row["cached"] > row["input"]:
        raise ValueError(_ERROR)
    if row["cost"] is not None:
        if type(row["cost"]) is not int or row["cost"] < 0:
            raise ValueError(_ERROR)


def _fraction(numerator, denominator):
    return numerator / denominator if denominator else None


def _saving(offered, baseline):
    if baseline is None or baseline == 0 or offered is None:
        return None
    return 1 - offered / baseline


def _totals(rows, known_cost):
    result = {field: sum(row[field] for row in rows)
              for field in ("input", "cached", "output")}
    result["total"] = result["input"] + result["output"]
    result["cost"] = sum(row["cost"] for row in rows) if known_cost else None
    return result


def _provider_report(groups):
    offered_rows = []
    complete = []
    unpaired = 0
    for arms in groups:
        if "offered" in arms:
            offered_rows.append(arms["offered"])
        if len(arms) != 2:
            unpaired += 1
        elif arms["offered"]["mode"] != "invalid":
            complete.append(arms)
    offered_count = len(offered_rows)
    delta = sum(row["mode"] in ("delta", "mixed") for row in offered_rows)
    full = sum(row["mode"] == "full" for row in offered_rows)
    invalid = sum(row["mode"] == "invalid" for row in offered_rows)
    known_cost = bool(complete) and all(
        row["cost"] is not None for arms in complete for row in arms.values()
    )
    totals = {
        arm: _totals([arms[arm] for arms in complete], known_cost)
        for arm in ("baseline", "offered")
    }
    return {
        "offered_count": offered_count,
        "delta_use_count": delta,
        "delta_use_fraction": _fraction(delta, offered_count),
        "full_fallback_count": full,
        "full_fallback_fraction": _fraction(full, offered_count),
        "invalid_count": invalid,
        "invalid_fraction": _fraction(invalid, offered_count),
        "unpaired_count": unpaired,
        "paired_count": len(complete),
        "paired_totals": totals,
        "savings": {
            field: _saving(totals["offered"][field], totals["baseline"][field])
            for field in ("total", "output", "cost")
        },
    }


def report(rows):
    """Validate all measurements and return a summary without mutating rows."""
    if type(rows) is not list:
        raise ValueError(_ERROR)
    groups = {provider: {} for provider in _PROVIDERS}
    for row in rows:
        _validate(row)
        arms = groups[row["provider"]].setdefault(row["pair"], {})
        if row["arm"] in arms:
            raise ValueError(_ERROR)
        arms[row["arm"]] = row
    return {"providers": {
        provider: _provider_report(groups[provider].values())
        for provider in _PROVIDERS
    }}


def _json_object(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError(_ERROR)
        result[key] = value
    return result


def _reject_constant(value):
    raise ValueError(_ERROR)


def main():
    """Read one JSON array; return a process exit status."""
    try:
        rows = json.loads(
            sys.stdin.read(), object_pairs_hook=_json_object,
            parse_constant=_reject_constant,
        )
        encoded = json.dumps(report(rows), allow_nan=False, sort_keys=True)
    except (ValueError, OverflowError, UnicodeError, OSError, RecursionError):
        sys.stderr.write(_ERROR + "\n")
        return 2
    sys.stdout.write(encoded + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
