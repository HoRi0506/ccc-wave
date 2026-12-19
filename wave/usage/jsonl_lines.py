"""Optional native JSONL line ends via ccc_jsonl_ends; any doubt falls back."""

try:
    import ctypes as _ctypes
except Exception:  # pragma: no cover - ctypes unavailable
    _ctypes = None

EXPORT = "ccc_jsonl_ends"
CAPACITY = 8192
MIN_SIZE = 32 * 1024
LARGE_SIZE = 1024 * 1024
MAX_SIZE = 8 * 1024 * 1024
BYTES_PER_ROW = 2048


def bind(library, functions, ctypes):
    """Register ccc_jsonl_ends with its exact ABI when the library exports it."""
    function = getattr(library, EXPORT, None)
    if function is None:
        return
    function.argtypes = [
        ctypes.c_char_p, ctypes.c_int64,
        ctypes.POINTER(ctypes.c_uint32), ctypes.c_int64,
    ]
    function.restype = ctypes.c_int64
    functions[EXPORT] = function


def capacity_for(size):
    """Owned output rows: size // 2048 below 1 MiB, CAPACITY from 1 MiB up."""
    if size >= LARGE_SIZE:
        return CAPACITY
    return size // BYTES_PER_ROW


def _native_functions():
    """Return the loaded native_metrics table, or None when unavailable."""
    try:
        if __package__:
            from . import native_metrics
        else:
            import native_metrics
        functions = native_metrics._load()
    except Exception:
        return None
    return functions if type(functions) is dict else None


def _signature_ok(function):
    """Require the exact host-verified ctypes signature before any call."""
    c = _ctypes
    expected = (c.c_char_p, c.c_int64, c.POINTER(c.c_uint32), c.c_int64)
    if not callable(function):
        return False
    argtypes = getattr(function, "argtypes", None)
    restype = getattr(function, "restype", None)
    if type(argtypes) not in (list, tuple) or len(argtypes) != len(expected):
        return False
    if restype is not c.c_int64:
        return False
    return all(actual is wanted for actual, wanted in zip(argtypes, expected))


def _valid(raw, offsets):
    """Every LF exactly once, strictly increasing; len ends unterminated data."""
    size = len(raw)
    unterminated = not raw.endswith(b"\n")
    previous = -1
    for end in offsets:
        if type(end) is not int or not previous < end <= size:
            return False
        if raw.find(b"\n", previous + 1, end) != -1:
            return False
        if end < size:
            if raw[end] != 10:
                return False
        elif not unterminated:
            return False
        previous = end
    return previous == (size if unterminated else size - 1)


def line_ends(raw):
    """Return validated exclusive line ends, or None to use splitlines."""
    if _ctypes is None or type(raw) is not bytes:
        return None
    if not MIN_SIZE <= len(raw) <= MAX_SIZE or b"\r" in raw:
        return None
    capacity = capacity_for(len(raw))
    if type(capacity) is not int or not 1 <= capacity <= CAPACITY:
        return None
    functions = _native_functions()
    function = None if functions is None else functions.get(EXPORT)
    if function is None or not _signature_ok(function):
        return None
    ends = (_ctypes.c_uint32 * capacity)()
    try:
        count = function(raw, len(raw), ends, capacity)
    except Exception:
        return None
    # -1 (rows exceed capacity) or any count beyond the owned buffer: the
    # partial output is ignored and splitlines stays authoritative.
    if type(count) is not int or not 1 <= count <= capacity:
        return None
    offsets = ends[:count]
    return offsets if _valid(raw, offsets) else None


def decode_ends(raw, decoder, ends):
    """Decode each line slice in order; decoder errors propagate untouched."""
    result = []
    start = 0
    for end in ends:
        result.append(decoder(raw[start:end]))
        start = end + 1
    return result
