"""CCC orchestrator decision support."""


def capacity(mac_level, available, total):
    """Return one worker under memory pressure, otherwise two."""
    if type(mac_level) is int and mac_level in (2, 4):
        return 1

    if (
        type(available) is int
        and type(total) is int
        and total > 0
        and 0 <= available <= total
        and available * 10 < total
    ):
        return 1

    return 2
