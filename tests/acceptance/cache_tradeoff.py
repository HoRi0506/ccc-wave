"""CCC benchmark decision support."""


def _totals(rows):
    total_input = 0
    total_units = 0
    total_uncached = 0
    for row in rows:
        if not isinstance(row, dict) or row.get("valid") is not True:
            return None
        input_count = row.get("input")
        cached_count = row.get("cached")
        units = row.get("units")
        if any(type(value) is not int for value in (input_count, cached_count, units)):
            return None
        if input_count <= 0 or units <= 0 or not 0 <= cached_count <= input_count:
            return None
        total_input += input_count
        total_units += units
        total_uncached += input_count - cached_count
    return total_input, total_units, total_uncached


def beneficial(baseline, trial):
    """Check for lower input and units without increased uncached input."""
    if not isinstance(baseline, list) or not isinstance(trial, list):
        return False
    if len(baseline) < 2 or len(trial) < 2 or len(baseline) != len(trial):
        return False
    baseline_totals = _totals(baseline)
    trial_totals = _totals(trial)
    if baseline_totals is None or trial_totals is None:
        return False
    return (
        trial_totals[0] < baseline_totals[0]
        and trial_totals[1] < baseline_totals[1]
        and trial_totals[2] <= baseline_totals[2]
    )
