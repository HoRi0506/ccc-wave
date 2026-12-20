"""Checked optional diagnostics and turn selection with legacy fallback."""

import importlib
import itertools
import re

try:
    if __package__:
        from . import native_metrics as _native_metrics
    else:
        import native_metrics as _native_metrics
except Exception:  # Optional native support must not prevent legacy filtering.
    _native_metrics = None


_TURN_INDEX = "ccc_turn_index"
_REPLY_DIAGNOSTIC = "ccc_reply_diagnostic"
_REPLY_BOUNDARY = "ccc_reply_boundary"
_REPLY_THREAD = "ccc_reply_thread"
_MAX_EVENTS = 8192
_MIN_BOUNDARY_EVENTS = 64
_DIAGNOSTICS = ("codex.boundary", "codex.turn_failed", "codex.event",
                "codex.message_missing", "codex.message_multiple",
                "codex.thread_uuid", "codex.answer_json")
_THREAD_ID = re.compile(  # ASCII classes, no IGNORECASE; callers bound length first.
    r'[0-9a-fA-F]{32}|[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}', re.ASCII)


def bind(library, functions, ctypes):
    """Bind independent optional exports, without invoking any export."""
    for name, arguments in (
        (_TURN_INDEX, [ctypes.c_char_p, ctypes.c_int64]),
        (_REPLY_DIAGNOSTIC, [ctypes.c_char_p, ctypes.c_int64] * 2),
        (_REPLY_BOUNDARY, [ctypes.c_int64] * 3),
        (_REPLY_THREAD, [ctypes.c_char_p, ctypes.c_int64]),
        ("ccc_reply_body", [ctypes.c_int64] * 3),  # Used by reply_body.py.
    ):
        try:
            function = getattr(library, name)
            function.argtypes = arguments
            function.restype = ctypes.c_int64
        except Exception:
            functions.pop(name, None)
            continue
        functions[name] = function


def _signature(function, expected, restype):
    arguments = getattr(function, "argtypes", None)
    return (
        type(arguments) in (list, tuple)
        and len(arguments) == len(expected)
        and all(actual is wanted for actual, wanted in zip(arguments, expected))
        and getattr(function, "restype", None) is restype
    )


def _turn_signature(function, ctypes):
    return _signature(function, [ctypes.c_char_p, ctypes.c_int64], ctypes.c_int64)


def _native_turns(events):
    if _native_metrics is None or type(events) is not list:
        return None
    if not 1 <= len(events) <= _MAX_EVENTS:
        return None
    if not all(type(event) is dict for event in events):
        return None
    try:
        functions = _native_metrics._load()
        if functions is None:
            return None
        function = functions.get(_TURN_INDEX)
        ctypes = _native_metrics._ctypes
        if function is None or ctypes is None or not _turn_signature(function, ctypes):
            return None
        packed = bytes(1 if event.get('type') == 'turn.completed' else 0
                       for event in events)
        result = function(packed, len(packed))
        if type(result) is not int:
            return None
        completed = packed.count(b'\x01')
        if result == 0:
            # Zero reports no or multiple completed turns; one completion is invalid.
            if completed == 0:
                return []
            if completed > 1:
                return list(itertools.compress(events, packed))
            return None
        if not 1 <= result <= len(packed):
            return None
        if completed != 1 or packed.find(b'\x01') != result - 1:
            return None
        return [events[result - 1]]
    except Exception:
        # Optional ABI failures fall back without logging event contents.
        return None


def select_turns(events):
    """Return every completed turn, retaining duplicates and selected identity."""
    selected = _native_turns(events)
    if selected is not None:
        return selected
    # Keep legacy errors outside the native fallback boundary.
    return [e for e in events if e.get('type') == 'turn.completed']


def _reply_signature(function, ctypes):
    return _signature(function, [ctypes.c_char_p, ctypes.c_int64] * 2, ctypes.c_int64)


def _boundary_signature(function, ctypes):
    return _signature(function, [ctypes.c_int64] * 3, ctypes.c_int64)


def _reply_tag(event, index, size):
    if type(event) is not dict:
        return 0
    kind = event.get('type')
    if index == 0:
        return 1 if kind == 'thread.started' else 7
    if index == 1:
        return 2 if kind == 'turn.started' else 7
    if index == size - 1:
        return 3 if kind == 'turn.completed' else 4 if kind == 'turn.failed' else 7
    item = event.get('item')
    if type(item) is dict:
        if item.get('type') == 'reasoning' and kind in (
            'item.started', 'item.updated', 'item.completed',
        ):
            return 5
        if (item.get('type') == 'agent_message' and 'text' in item
                and kind == 'item.completed'):
            return 6
    return 7


def _reply_expected(tags):
    size = len(tags)
    if size < 3 or tags[:2] != b'\x01\x02':
        return 1
    if tags[-1] == 4:
        return 2
    if tags[-1] != 3:
        return 1
    end = size - 1
    count = tags.count(6, 2, end)
    if count + tags.count(5, 2, end) != size - 3:
        return 3
    return 4 if count == 0 else 5 if count > 1 else 7


def _boundary(events):
    """Return (three tags, expected 1 or 2) when the boundary decides, else None."""
    size = len(events)
    if size < _MIN_BOUNDARY_EVENTS:
        return None
    tags = (_reply_tag(events[0], 0, size), _reply_tag(events[1], 1, size),
            _reply_tag(events[-1], size - 1, size))
    if tags[0] != 1 or tags[1] != 2:
        return tags, 1
    if tags[2] == 3:
        return None
    return tags, 2 if tags[2] == 4 else 1


def _reply_thread(event):
    if 'thread_id' not in event:
        return b''
    value = event['thread_id']
    if type(value) is not str:
        return None
    if not value:
        return b''
    if len(value) not in (32, 36) or _THREAD_ID.fullmatch(value) is None:
        return None
    return value.encode('ascii')


def _reply_function(functions):
    function = None if functions is None else functions.get(_REPLY_DIAGNOSTIC)
    ctypes = _native_metrics._ctypes
    if function is None or ctypes is None or not _reply_signature(function, ctypes):
        return None
    return function


def _full_diagnosis(events, functions, tags=None):
    tags = tags or bytes(_reply_tag(event, index, len(events))
                         for index, event in enumerate(events))
    expected = 7 if tags is True or tags == b'\x01\x02\x06\x03' else _reply_expected(tags)
    single = expected == 7  # Intermediate marker: exactly one valid message.
    thread = _reply_thread(events[0]) if single else b''
    if thread is None:
        return None
    if single and not thread:
        expected = 6
    functions = _native_metrics._load() if functions is None else functions
    function = _reply_function(functions)  # Required and signed even if unused.
    if function is None:
        return None
    helper = functions.get(_REPLY_THREAD) if single else None
    if helper is not None and not _turn_signature(helper, _native_metrics._ctypes):
        return None  # The thread export shares the (c_char_p, c_int64) shape.
    if tags is True and helper is None:
        return None
    result = (function(tags, len(tags), thread, len(thread)) if helper is None
              else helper(thread, len(thread)))
    if type(result) is not int or not 1 <= result <= 7 or result != expected:
        return None
    return _DIAGNOSTICS[result - 1]


def _body():
    try:  # A missing optional helper keeps the original full diagnosis path.
        return importlib.import_module(
            '.reply_body' if __package__ else 'reply_body', __package__)
    except Exception:
        return None


def diagnose(events):
    """Return a checked fixed label for an already rejected reply, or None."""
    if _native_metrics is None or type(events) is not list:
        return None
    if not 1 <= len(events) <= _MAX_EVENTS:
        return None
    try:
        boundary = _boundary(events)
        if boundary is None:
            body = _body() if len(events) >= _MIN_BOUNDARY_EVENTS else None
            return _full_diagnosis(events, None) if body is None else body.route(
                events, _native_metrics, _reply_function, _reply_tag, _full_diagnosis)
        tags, expected = boundary
        functions = _native_metrics._load()
        if _reply_function(functions) is None:
            return None
        function = functions.get(_REPLY_BOUNDARY)
        if function is None:
            return _full_diagnosis(events, functions)
        if not _boundary_signature(function, _native_metrics._ctypes):
            return None
        result = function(*tags)
        if type(result) is not int or result != expected:
            return None
        return _DIAGNOSTICS[result - 1]
    except Exception:
        # The facade performs legacy classification; event contents never escape.
        return None
