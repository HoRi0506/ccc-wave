"""CCC orchestrator decision support."""


def valid(samples):
    """Check for a sequence of ones and twos bounded by twos."""
    if not isinstance(samples, list) or len(samples) < 3:
        return False
    if samples[0] != 2 or samples[-1] != 2:
        return False

    has_one = False
    for sample in samples:
        if type(sample) is not int or sample not in (1, 2):
            return False
        if sample == 1:
            has_one = True
    return has_one
