"""Optional ctypes binding and checks for the native ccc_fork_json parser.

ABI: ccc_fork_json(n: i64, ptr: *const u8) synchronously reads exactly n bytes
and returns a repr(C) struct of three i64 fields (input, cached, output); all
-1 means unsupported. counts() returns None on any doubt so the caller replays
the unchanged Python parser; that fallback is intentional, not an error.
"""

try:
    import ctypes as _ctypes
except Exception:  # pragma: no cover - ctypes unavailable
    _ctypes = None

NAME = 'ccc_fork_json'
MAX_BYTES = 8388608
I64_MAX = 2 ** 63 - 1
_NAMES = ('input', 'cached', 'output')

if _ctypes is not None:
    class ForkJsonReply(_ctypes.Structure):
        """repr(C) reply of ccc_fork_json: input, cached, output."""
        _fields_ = [(name, _ctypes.c_int64) for name in _NAMES]
    _ARGTYPES = (_ctypes.c_int64, _ctypes.c_char_p)
else:  # pragma: no cover - ctypes unavailable
    ForkJsonReply = None
    _ARGTYPES = ()


def _layout_ok():
    """Check the reply Structure is three contiguous i64 fields."""
    if ForkJsonReply is None:
        return False
    try:
        fields = tuple(ForkJsonReply._fields_)
        return (tuple(name for name, _ in fields) == _NAMES
                and all(kind is _ctypes.c_int64 for _, kind in fields)
                and _ctypes.sizeof(_ctypes.c_int64) == 8
                and _ctypes.sizeof(ForkJsonReply) == 24
                and tuple(getattr(ForkJsonReply, name).offset
                          for name in _NAMES) == (0, 8, 16))
    except Exception:
        return False


_LAYOUT_OK = _layout_ok()


def bind(library, functions, ctypes):
    """Register ccc_fork_json in functions when the library exports it."""
    if ctypes is None or ctypes is not _ctypes or not _LAYOUT_OK:
        return
    function = getattr(library, NAME, None)
    if function is None:
        return
    function.argtypes = [ctypes.c_int64, ctypes.c_char_p]
    function.restype = ForkJsonReply
    functions[NAME] = function


def _bound(function):
    """True only for the exact signature bind() installed (read-only check)."""
    if function is None:
        return False
    if getattr(function, 'restype', None) is not ForkJsonReply:
        return False
    argtypes = tuple(getattr(function, 'argtypes', None) or ())
    return (len(argtypes) == len(_ARGTYPES) == 2
            and all(got is want for got, want in zip(argtypes, _ARGTYPES)))


def counts(functions, raw):
    """Return (input, cached, output) plain ints from native, else None."""
    if not _LAYOUT_OK or type(raw) is not bytes or type(functions) is not dict:
        return None
    size = len(raw)
    if not 1 <= size <= MAX_BYTES:
        return None
    try:
        function = functions.get(NAME)
        if not _bound(function):
            return None
        reply = function(size, raw)
        if type(reply) is not ForkJsonReply:
            return None
        values = (reply.input, reply.cached, reply.output)
    except Exception:
        return None
    if not all(type(value) is int and 0 <= value <= I64_MAX for value in values):
        return None
    return values if values[1] <= values[0] else None
