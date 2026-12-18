"""Optional struct-returning counts export, used only by the ctypes adapter."""

_SYMBOL = "ccc_sum_batch"
_COUNT_LIMIT = 10 ** 12


def bind(library, functions, ctypes):
    """Bind the optional export without disabling any existing exports."""
    try:
        function = getattr(library, _SYMBOL, None)
        if function is None:
            return

        class Counts(ctypes.Structure):
            _fields_ = [
                ("input", ctypes.c_int64),
                ("output", ctypes.c_int64),
                ("cached", ctypes.c_int64),
                ("written", ctypes.c_int64),
            ]

        function.argtypes = [ctypes.c_int64, ctypes.POINTER(ctypes.c_int64)]
        function.restype = Counts
        functions[_SYMBOL] = function
    except Exception:
        return


def sum_columns(functions, fields, row_count, array):
    """Borrow the adapter's validated buffer, returning None to request fallback.

    Only exact tuples of two through four exact field indices use batching.
    The adapter retains ownership of the array throughout the synchronous call.
    """
    if type(fields) is not tuple or not 2 <= len(fields) <= 4:
        return None
    if any(type(field) is not int or not 0 <= field < 4 for field in fields):
        return None
    try:
        function = functions.get(_SYMBOL)
        if function is None:
            return None
        result = function(row_count, array)
        if type(result) is not function.restype:
            return None
        values = (result.input, result.output, result.cached, result.written)
        if any(type(value) is not int or not -1 <= value <= _COUNT_LIMIT
               for value in values):
            return None
        return tuple(values[field] for field in fields)
    except Exception:
        return None
