"""Single-load ctypes adapter for ccc_metrics (ABI v1).

Only the fixed installed payload/target/ccc-shared library is considered.
Missing ctypes, unsafe paths, incompatible libraries or required exports
 disable native calls. Optional exports can be absent independently.
Session/inotify pointer exports are adapter-only; required ccc_sum is
also available through call().
"""

import os
import sys
import threading
from pathlib import Path
try:
    import ctypes as _ctypes
except Exception:  # pragma: no cover - ctypes unavailable
    _ctypes = None

ABI_VERSION = 1
COUNT_LIMIT = 10 ** 12
_I64_MIN = -(2 ** 63)
_I64_MAX = 2 ** 63 - 1
_ROW_WIDTH = 4
_CELL_BYTES = 8
_SUM = "ccc_sum"
_LISTING = "ccc_session_listing"
_SCALAR_ARITY = {
    "ccc_version": 0,
    "ccc_cost": 6,
    "ccc_cache": 3,
    "ccc_state": 1,
    "ccc_retry": 4,
    "ccc_history": 5,
    "ccc_delivery": 3,
    "ccc_connection": 3,
    "ccc_rank": 2,
    "ccc_worker": 3,
    "ccc_model": 3,
    "ccc_effort": 2,
    "ccc_ready": 5,
    "ccc_file": 3,
    "ccc_gaps": 2,
    "ccc_lsp": 3,
    "ccc_env": 3,
    "ccc_resume": 4,
    "ccc_turn": 4,
    "ccc_reuse": 4,
    "ccc_retryable": 4,
    "ccc_remove": 2,
    "ccc_interrupt": 2,
    "ccc_apply": 3,
    "ccc_rollback": 2,
    "ccc_route": 3,
    "ccc_admit": 4,
    "ccc_collect": 2,
    "ccc_after": 2,
    "ccc_end": 3,
    "ccc_peer": 4,
    "ccc_diagnostic": 2,
}
_OPTIONAL_SCALAR_ARITY = {
    "ccc_fork_delta": 7,
    "ccc_handoff": 3,
    "ccc_child_grace": 4,
    "ccc_exit_register": 3,
    "ccc_exit_release": 1,
    "ccc_exit_wait": 3,
    "ccc_exit_many": 9,
    "ccc_viewer_busy": 3,
    "ccc_group_exists": 1,
    "ccc_setup_checks": 5,
    "ccc_setup_ready": 4,
    "ccc_poll_event": 5,
}
_UNLOADED = object()
_lock = threading.Lock()
_functions = _UNLOADED


def count(value):
    """Return value when it is an exact int in 0..10**12, else -1."""
    if type(value) is int and 0 <= value <= COUNT_LIMIT:
        return value
    return -1

def _is_i64(value):
    return type(value) is int and _I64_MIN <= value <= _I64_MAX

def _library_path():
    if sys.platform == "darwin":
        suffix = ".dylib"
    elif sys.platform.startswith("linux"):
        suffix = ".so"
    else:
        return None
    root = Path(__file__).resolve().parents[2]
    return root / "target" / "ccc-shared" / ("libccc_metrics" + suffix)

def _safe_library(path):
    try:
        if not path.is_absolute() or path.is_symlink() or not path.is_file():
            return False
        return os.path.realpath(str(path)) == str(path)
    except (OSError, ValueError):
        return False

def _bind_listing(library, functions):
    """Bind the optional pointer export; older libraries simply lack it."""
    function = getattr(library, _LISTING, None)
    if function is None:
        return
    function.argtypes = [_ctypes.c_char_p] + [_ctypes.c_int64] * 3
    function.restype = _ctypes.c_int64
    functions[_LISTING] = function

def _bind_inotify(library, functions):
    for name, arity in (("ccc_inotify_removed", 2), ("ccc_inotify_watch", 3)):
        function = getattr(library, name, None)
        if function is not None:
            function.argtypes = [_ctypes.c_char_p] + [_ctypes.c_int64] * (arity - 1)
            function.restype = _ctypes.c_int64
            functions[name] = function

def _bind(library):
    c_int64 = _ctypes.c_int64
    functions = {}
    for name, arity in {**_SCALAR_ARITY, **_OPTIONAL_SCALAR_ARITY}.items():
        try:
            function = getattr(library, name)
        except AttributeError:
            if name in _OPTIONAL_SCALAR_ARITY:
                continue
            raise
        function.argtypes = [c_int64] * arity
        function.restype = c_int64
        functions[name] = function
    function = getattr(library, _SUM)
    function.argtypes = [c_int64, c_int64, _ctypes.POINTER(c_int64)]
    function.restype = c_int64
    functions[_SUM] = function
    _bind_listing(library, functions)
    _bind_inotify(library, functions)
    return functions

def _open():
    if _ctypes is None:
        return None
    try:
        path = _library_path()
    except (IndexError, OSError, ValueError):
        return None
    if path is None or not _safe_library(path):
        return None
    try:
        functions = _bind(_ctypes.CDLL(str(path)))
        if functions["ccc_version"]() != ABI_VERSION:
            return None
    except (OSError, AttributeError, TypeError, ValueError):
        return None
    return functions

def _load():
    global _functions
    if _functions is _UNLOADED:
        with _lock:
            if _functions is _UNLOADED:
                _functions = _open()
    return _functions

def available():
    """Return True when a compatible library is loaded."""
    return _load() is not None

def _invoke(function, args):
    try:
        result = function(*args)
    except (_ctypes.ArgumentError, TypeError, ValueError, OverflowError):
        return -1
    return result if _is_i64(result) else -1

def _is_row_array(value, rows):
    """Check element type and real buffer capacity, never overridable len."""
    if not isinstance(value, _ctypes.Array):
        return False
    if getattr(type(value), "_type_", None) is not _ctypes.c_int64:
        return False
    if _ctypes.sizeof(_ctypes.c_int64) != _CELL_BYTES:
        return False
    try:
        capacity = _ctypes.sizeof(value)
    except (TypeError, ValueError):
        return False
    if type(capacity) is not int:
        return False
    return capacity >= _ROW_WIDTH * rows * _CELL_BYTES

def _call_sum(function, args):
    if len(args) != 3:
        return -1
    field, rows, array = args
    if not (_is_i64(field) and _is_i64(rows)) or rows < 0:
        return -1
    if not _is_row_array(array, rows):
        return -1
    return _invoke(function, args)

def call(name, *args):
    """Call a ccc_ export by full name; return int, or None if unavailable."""
    if type(name) is not str:
        return None
    arity = _SCALAR_ARITY.get(name, _OPTIONAL_SCALAR_ARITY.get(name))
    if name != _SUM and arity is None:
        return None
    functions = _load()
    if functions is None or name not in functions:
        return None
    if name == _SUM:
        return _call_sum(functions[name], args)
    if len(args) != arity:
        return -1
    if not all(_is_i64(arg) for arg in args):
        return -1
    return _invoke(functions[name], args)

def _valid_rows(rows):
    for row in rows:
        if type(row) is not tuple or len(row) != _ROW_WIDTH:
            return False
        if not all(_is_i64(cell) for cell in row):
            return False
    return True

def sum_columns(rows, fields):
    """Return a tuple of raw ccc_sum results per field, or None.

    rows is a non-empty list of 4-tuples of i64 cells in the order
    [input, output, cached, cache_write]. None means the library is
    unavailable or the rows are malformed; -1 marks an invalid sum.
    """
    if _ctypes is None or type(rows) is not list or not rows:
        return None
    if not _valid_rows(rows) or _load() is None:
        return None
    cells = [cell for row in rows for cell in row]
    array = (_ctypes.c_int64 * len(cells))(*cells)
    results = tuple(call(_SUM, field, len(rows), array) for field in fields)
    if any(result is None for result in results):
        return None
    return results
