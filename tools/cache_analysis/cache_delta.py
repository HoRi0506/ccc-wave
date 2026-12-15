# CCC cache analysis


def saving(before, after):
    """Return the fractional reduction, or None when before is zero."""
    if before == 0:
        return None
    return (before - after) / before
