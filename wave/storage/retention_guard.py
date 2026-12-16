"""Preliminary eligibility for opt-in compaction of explicit selections."""


def eligible(enabled, days, state, verified, source, packed):
    """Check eligibility; callers must lock and validate all remaining safeguards."""
    return (
        enabled is True
        and verified is True
        and type(days) is int
        and 1 <= days <= 36500
        and type(state) is str
        and state in ("copied", "exists")
        and type(source) is int
        and type(packed) is int
        and 0 < packed < source
    )
