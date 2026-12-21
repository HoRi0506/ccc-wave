"""Optional ccc_cost_pair export: actual and baseline cost from one native call.

Any doubt returns None so callers keep the existing scalar estimate paths.
"""

import ctypes

_SYMBOL = "ccc_cost_pair"
_FIELDS = ("actual", "baseline")
_USAGE_LIMIT = 10 ** 9
_AMOUNT_LIMIT = 9 * 10 ** 15
_MODELS = {
    ("codex", "gpt-6.1-sol"): 1,
    ("claude", "claude-opus-5-5"): 2,
    ("claude", "claude-opus-5-6"): 2,
}


def bind(library, functions, ctypes):
    """Register the export once per load, only when its declared ABI validates."""
    try:
        function = getattr(library, _SYMBOL, None)
        if function is None:
            return

        class CostPair(ctypes.Structure):
            _fields_ = [("actual", ctypes.c_int64), ("baseline", ctypes.c_int64)]

        function.argtypes = [ctypes.c_int64] * 6
        function.restype = CostPair
        if valid_binding(function, ctypes):
            functions[_SYMBOL] = function
    except Exception:
        return


def valid_binding(function, ctypes):
    """Six exact c_int64 arguments; Structure {actual@0, baseline@8} of size 16."""
    try:
        c_int64 = ctypes.c_int64
        if ctypes.sizeof(c_int64) != 8:
            return False
        argtypes = function.argtypes
        if type(argtypes) not in (list, tuple) or len(argtypes) != 6:
            return False
        for kind in argtypes:
            if kind is not c_int64:
                return False
        restype = function.restype
        if not isinstance(restype, type) or not issubclass(restype, ctypes.Structure):
            return False
        fields = restype._fields_
        if type(fields) not in (list, tuple) or len(fields) != 2:
            return False
        for field, name in zip(fields, _FIELDS):
            if (type(field) is not tuple or len(field) != 2 or type(field[0]) is not str
                    or field[0] != name or field[1] is not c_int64):
                return False
        actual, baseline = restype.actual, restype.baseline
        return (actual.offset == 0 and actual.size == 8 and baseline.offset == 8
                and baseline.size == 8 and ctypes.sizeof(restype) == 16)
    except Exception:
        return False


def _load():
    if __package__:
        from . import native_metrics
    else:
        import native_metrics
    return native_metrics._load()


def _arguments(role, usage):
    """Native arguments for exact plain dicts within the verified contract, else None."""
    if type(role) is not dict or type(usage) is not dict:
        return None
    provider, model = role.get("provider"), role.get("model")
    if type(provider) is not str or type(model) is not str:
        return None
    code = _MODELS.get((provider, model))
    if code is None:
        return None
    write = usage.get("cache_write")
    if write is None and provider == "codex":
        write = 0
    hour = usage["cache_hour"] if "cache_hour" in usage else 0
    values = (usage.get("input"), usage.get("cached"), usage.get("output"), write, hour)
    for value in values:
        if type(value) is not int or not 0 <= value <= _USAGE_LIMIT:
            return None
    total, cached, output, write, hour = values
    if cached + write > total or hour > write:
        return None
    if provider == "codex" and hour != 0:
        return None
    return code, total, cached, output, write, hour


def pair(role, usage, functions=None):
    """Return (actual, baseline - actual) from one validated native call, else None.

    The signed saving may be negative. All validation runs inside the guard so
    hostile keys or values cannot escape into the caller.
    """
    try:
        arguments = _arguments(role, usage)
        if arguments is None:
            return None
        if functions is None:
            functions = _load()
        if type(functions) is not dict:
            return None
        function = functions.get(_SYMBOL)
        if function is None or not valid_binding(function, ctypes):
            return None
        restype = function.restype
        result = function(*arguments)
        if type(result) is not restype:
            return None
        actual, baseline = result.actual, result.baseline
        if type(actual) is not int or type(baseline) is not int:
            return None
        if not 0 <= actual <= _AMOUNT_LIMIT or not 0 <= baseline <= _AMOUNT_LIMIT:
            return None
        return actual, baseline - actual
    except Exception:
        return None
