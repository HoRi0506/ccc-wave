"""CCC model eligibility decision support; grants no execution authority."""

try:
    from native_metrics import call as _native_call
except ImportError:
    _native_call = None

_MODELS = ("gpt-6.1-sol", "gpt-6.2-sol")
_FALLBACK = object()


def _native(name, *args):
    """Return an exact int from the optional native export, else None."""
    if _native_call is None:
        return None
    try:
        result = _native_call(name, *args)
    except Exception:
        return None
    return result if type(result) is int else None


def _effort_mask(efforts):
    """Return high=1|xhigh=2 for a plain list/tuple of str, else None."""
    if type(efforts) not in (list, tuple):
        return None
    if not all(type(effort) is str for effort in efforts):
        return None
    return (1 if "high" in efforts else 0) | (2 if "xhigh" in efforts else 0)


def _native_choice(available, preferred):
    """Return the native decision, or _FALLBACK for the original logic."""
    if type(available) is not dict:
        return _FALLBACK
    if not all(type(key) is str for key in available):
        return _FALLBACK
    if preferred is None:
        preference, models = 0, _MODELS
    elif type(preferred) is str and preferred in _MODELS:
        preference, models = _MODELS.index(preferred) + 1, (preferred,)
    else:
        return _FALLBACK
    masks = [0, 0]
    for model in models:
        mask = _effort_mask(available.get(model, ()))
        if mask is None:
            return _FALLBACK
        masks[_MODELS.index(model)] = mask
    result = _native("ccc_model", masks[0], masks[1], preference)
    if result == 0:
        return None
    if result in (1, 2) and preference in (0, result):
        return _MODELS[result - 1]
    return _FALLBACK


def choose(available, preferred):
    """Return a suitable allowed model, honoring an explicit preference."""
    native = _native_choice(available, preferred)
    if native is not _FALLBACK:
        return native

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
