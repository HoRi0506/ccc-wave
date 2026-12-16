"""CCC orchestrator decision support."""


def match(catalog, signals):
    """Return skill ids, in catalog order, with any trigger exactly equal to a signal.

    Matching is case sensitive. Inputs are not mutated.
    """
    signal_set = set(signals)
    return [
        skill_id
        for skill_id, triggers in catalog.items()
        if any(trigger in signal_set for trigger in triggers)
    ]
