# CCC cache analysis


def saving(before, after):
    """Return the fractional reduction, or None when before is zero."""
    if before == 0:
        return None
    return (before - after) / before


def write_share(total, written):
    """Return written / total, or None if written is unknown or total is zero."""
    if written is None or total == 0:
        return None
    return written / total
