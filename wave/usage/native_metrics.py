"""Single-load ctypes adapter for fixed ccc_metrics ABI v1; optional exports bind independently."""

import os
import sys
import threading
from importlib import import_module
from pathlib import Path
try:
    import ctypes as _ctypes
except Exception:  # pragma: no cover - ctypes unavailable
    _ctypes = None

try:
    from . import batch_counts as _batch_counts
except Exception:
    try:
        import batch_counts as _batch_counts
    except Exception:
        _batch_counts = None

ABI_VERSION = 1
COUNT_LIMIT = 10 ** 12
_I64_MIN, _I64_MAX = -(2 ** 63), 2 ** 63 - 1
_ROW_WIDTH, _CELL_BYTES = 4, 8
_SUM, _LISTING, _FORK_JSON, _QUEUE_DRIVE = "ccc_sum", "ccc_session_listing", "ccc_fork_json", "ccc_queue_drive"
_SCALAR_ARITY = {
    name: arity
    for arity, names in (
        (0, ("ccc_version",)),
        (1, ("ccc_state",)),
        (2, ("ccc_rank", "ccc_effort", "ccc_gaps", "ccc_remove",
             "ccc_interrupt", "ccc_rollback", "ccc_collect", "ccc_after",
             "ccc_diagnostic")),
        (3, ("ccc_cache", "ccc_delivery", "ccc_connection", "ccc_worker",
             "ccc_model", "ccc_file", "ccc_lsp", "ccc_env", "ccc_apply",
             "ccc_route", "ccc_end")),
        (4, ("ccc_retry", "ccc_resume", "ccc_turn", "ccc_reuse",
             "ccc_retryable", "ccc_admit", "ccc_peer")),
        (5, ("ccc_history", "ccc_ready")),
        (6, ("ccc_cost",)),
    )
    for name in names
}
_OPTIONAL_SCALAR_ARITY = {
    "ccc_collect_actions": 0, "ccc_dispatch_rules": 0, "ccc_queue_cycle": 0, "ccc_fork_delta": 7, "ccc_retry_plan": 7, "ccc_queue_replay": 8, "ccc_exit_many": 9,
    **dict.fromkeys(("ccc_merge_count", "ccc_child_count", "ccc_child_pending", "ccc_carry_gap", "ccc_lane_shape", "ccc_queue_next", "ccc_review_mode"), 2),
    **dict.fromkeys(("ccc_exit_release", "ccc_group_exists", "ccc_collect_order"), 1),
    **dict.fromkeys(("ccc_child_grace", "ccc_queue_recovery", "ccc_reuse_lane", "ccc_setup_ready"), 4),
    **dict.fromkeys(("ccc_code_impact", "ccc_code_split", "ccc_setup_checks", "ccc_poll_event", "ccc_queue_slot", "ccc_ticket_position", "ccc_ready_pick", "ccc_recovery_gate", "ccc_dispatch_pair", "ccc_retry_lanes", "ccc_settle_next"), 5),
    **dict.fromkeys(("ccc_claude_cache", "ccc_cleanup_mask", "ccc_dispatch_state", "ccc_handoff", "ccc_handoff_guard", "ccc_exit_register", "ccc_lane_predecessors", "ccc_restore_guard",
        "ccc_exit_wait", "ccc_viewer_busy", "ccc_usage_input", "ccc_hit", "ccc_runner_status", "ccc_queue_claim", "ccc_receipt_shape", "ccc_registration", "ccc_resume_order", "ccc_settle", "ccc_settle_effects", "ccc_stage_plan"), 3),
}
_UNLOADED = object()
_lock, _functions = threading.Lock(), _UNLOADED

def count(value):
    """Return value when it is an exact int in 0..10**12, else -1."""
    if type(value) is int and 0 <= value <= COUNT_LIMIT:
        return value
    return -1

def _is_i64(value):
    return type(value) is int and _I64_MIN <= value <= _I64_MAX

def _library_path():
    suffix = ".dylib" if sys.platform == "darwin" else ".so" if sys.platform.startswith("linux") else None
    if suffix is None:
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

def _bind_pointer(library, functions, exports):
    """Bind optional char-pointer exports; older libraries simply lack them."""
    for name, arity in exports:
        function = getattr(library, name, None)
        if function is not None:
            function.argtypes = [_ctypes.c_char_p] + [_ctypes.c_int64] * (arity - 1)
            function.restype = _ctypes.c_int64
            functions[name] = function

def _bind_listing(library, functions):
    _bind_pointer(library, functions, ((_LISTING, 4),))

def _bind_inotify(library, functions):
    _bind_pointer(library, functions, (("ccc_inotify_removed", 2), ("ccc_inotify_watch", 3)))

def _bind_module(module_name, export, library, functions):
    """Bind an optional export via sibling module.bind; failure leaves it absent."""
    try:
        module = import_module(("." if __package__ else "") + module_name, __package__ or None)
        module.bind(library, functions, _ctypes)
    except Exception:
        functions.pop(export, None)

def _bind(library):
    c_int64 = _ctypes.c_int64
    functions = {}
    for name, arity in {**_SCALAR_ARITY, **_OPTIONAL_SCALAR_ARITY}.items():
        if name in _OPTIONAL_SCALAR_ARITY and not hasattr(library, name):
            continue
        function = getattr(library, name)
        function.argtypes = [c_int64] * arity
        function.restype = c_int64
        functions[name] = function
    function = getattr(library, _SUM)
    function.argtypes = [c_int64, c_int64, _ctypes.POINTER(c_int64)]
    function.restype = c_int64
    functions[_SUM] = function
    _bind_listing(library, functions)
    _bind_inotify(library, functions)
    _bind_pointer(library, functions, (("ccc_graph_rows", 2), ("ccc_graph_evict", 2), ("ccc_py_plain", 2), ("ccc_queue_journal", 2), ("ccc_child_lease", 2)))
    _bind_fork_json(library, functions)
    function = getattr(library, _QUEUE_DRIVE, None)
    if function is not None:
        function.argtypes = [c_int64] * 5 + [_ctypes.CFUNCTYPE(c_int64, c_int64, c_int64)]
        function.restype = c_int64
        functions[_QUEUE_DRIVE] = function
    _bind_module("jsonl_lines", "ccc_jsonl_ends", library, functions)
    _bind_module("graph_lex", "ccc_graph_lex", library, functions)
    _bind_module("python_decls", "ccc_graph_decls", library, functions)
    _bind_module("message_phase", "ccc_message_phase", library, functions)
    _bind_module("event_summary", "ccc_turn_index", library, functions)
    if _batch_counts is not None:
        _batch_counts.bind(library, functions, _ctypes)
    return functions
def _bind_fork_json(library, functions):
    _bind_module("fork_json", _FORK_JSON, library, functions)
def _open():
    if _ctypes is None:
        return None
    try:
        path = _library_path()
        if path is None or not _safe_library(path):
            return None
        functions = _bind(_ctypes.CDLL(str(path)))
        return functions if functions["ccc_version"]() == ABI_VERSION else None
    except (IndexError, OSError, AttributeError, TypeError, ValueError):
        return None

def _load():
    global _functions
    if _functions is _UNLOADED:
        with _lock:
            if _functions is _UNLOADED:
                _functions = _open()
    return _functions

def _queue_driver(functions):
    return functions.get(_QUEUE_DRIVE) if isinstance(functions, dict) else None

def require_queue_driver():
    """Return ccc_queue_drive, reopening the library once if absent; callers keep callbacks (argtypes[5]) alive."""
    global _functions
    driver = _queue_driver(_load())
    if driver is None:
        with _lock:
            driver = _queue_driver(_functions)
            if driver is None:
                functions = _open()
                driver = _queue_driver(functions)
                if driver is not None:
                    _functions = functions
    if driver is None:
        raise RuntimeError(
            "missing/incompatible Rust queue engine; run ccc-wave setup, then restart this process")
    return driver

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
    if (not isinstance(value, _ctypes.Array)
            or getattr(type(value), "_type_", None) is not _ctypes.c_int64
            or _ctypes.sizeof(_ctypes.c_int64) != _CELL_BYTES):
        return False
    try:
        capacity = _ctypes.sizeof(value)
    except (TypeError, ValueError):
        return False
    return type(capacity) is int and capacity >= _ROW_WIDTH * rows * _CELL_BYTES

def _call_sum(function, args):
    if len(args) != 3:
        return -1
    field, rows, array = args
    if not (_is_i64(field) and _is_i64(rows)) or rows < 0 or not _is_row_array(array, rows):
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
    if len(args) != arity or not all(_is_i64(arg) for arg in args):
        return -1
    return _invoke(functions[name], args)

def _valid_rows(rows):
    return all(
        type(row) is tuple and len(row) == _ROW_WIDTH and all(_is_i64(cell) for cell in row)
        for row in rows)

def sum_columns(rows, fields):
    """Per-field raw ccc_sum (-1 invalid) over [input, output, cached, cache_write] i64 rows, or None."""
    if _ctypes is None or type(rows) is not list or not rows:
        return None
    row_count = len(rows)
    sum_rows = getattr(_batch_counts, "sum_rows", None)
    if sum_rows is not None:
        return sum_rows(
            rows, fields, row_count, _ctypes, _load, _valid_rows, _is_row_array, call)
    if not _valid_rows(rows) or _load() is None:
        return None
    cells = [cell for row in rows for cell in row]
    if len(cells) != row_count * _ROW_WIDTH or len(rows) != row_count:
        return None
    array = (_ctypes.c_int64 * len(cells))(*cells)
    if not _is_row_array(array, row_count):
        return None
    results = tuple(call(_SUM, field, row_count, array)
                    if len(rows) == row_count else None for field in fields)
    if any(result is None for result in results):
        return None
    return results
