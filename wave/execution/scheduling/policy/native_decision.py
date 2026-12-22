"""Shared guard for optional native decision calls."""


def exact_int(native_call, name, *args):
    """Return an exact int from native_call, or None so the caller falls back.

    Native code is optional: a missing binding, any call failure and any
    non-int reply (bool included) all mean "no native answer".
    """
    if native_call is None:
        return None
    try:
        result = native_call(name, *args)
    except Exception:
        return None
    return result if type(result) is int else None
