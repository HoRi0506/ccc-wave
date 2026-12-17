"""CCC model eligibility decision support; grants no execution authority."""


def choose(available, preferred):
    """Return a suitable allowed model, honoring an explicit preference."""
    allowed_models = ("gpt-6.1-sol", "gpt-6.2-sol")
    if preferred is not None:
        if preferred not in allowed_models:
            return None
        candidates = (preferred,)
    else:
        candidates = allowed_models

    for model in candidates:
        supported_efforts = available.get(model, ())
        if "high" in supported_efforts and "xhigh" in supported_efforts:
            return model
    return None
