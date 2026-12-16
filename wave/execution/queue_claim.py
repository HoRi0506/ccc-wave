def claimable(mode, pending, held):
    """Decide whether a claim may be admitted.

    Pure policy check. Returns True only when mode is exactly the str
    'queue' with pending False, or exactly 'resume' with pending True,
    and held is False. Both flags must be exact bool instances.
    Any other type or value (including unhashable inputs) yields False.
    """
    if type(mode) is not str:
        return False
    if type(pending) is not bool or type(held) is not bool:
        return False
    if held:
        return False
    if mode == 'queue':
        return pending is False
    if mode == 'resume':
        return pending is True
    return False
