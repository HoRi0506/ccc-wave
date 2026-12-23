"""Optional ctypes binding for the ccc_queue_drive callback export."""

EXPORT = "ccc_queue_drive"


def bind(library, functions, ctypes):
    """Register ccc_queue_drive(n, lo, hi, accepted, limit, callback) when exported.

    Callers build the callback with the type at function.argtypes[5] and must
    keep it referenced for the whole call. Older libraries lack the export, so
    it stays absent from functions.
    """
    function = getattr(library, EXPORT, None)
    if function is None:
        return
    c_int64 = ctypes.c_int64
    callback = ctypes.CFUNCTYPE(c_int64, c_int64, c_int64)
    function.argtypes = [c_int64] * 5 + [callback]
    function.restype = c_int64
    functions[EXPORT] = function
