"""Audit resumed-run lane coverage without execution authority."""


def consistent(count, reused, invoked):
    """Return whether reused and invoked lanes partition the full run."""
    if type(count) is not int or not 2 <= count <= 8:
        return False
    if type(reused) is not list or type(invoked) is not list:
        return False
    if not reused or not invoked:
        return False

    seen = set()
    for lanes in (reused, invoked):
        for lane in lanes:
            if type(lane) is not int or not 1 <= lane <= count:
                return False
            if lane in seen:
                return False
            seen.add(lane)

    return len(seen) == count
