"""Checked body diagnostics for large rejected replies with completed headers.

event_summary imports this helper lazily in package or flat installs; when it
is missing, event_summary keeps its original full diagnosis path.
"""

REPLY_BODY = "ccc_reply_body"
_MIN_EVENTS = 64
_MAX_EVENTS = 8192
_HEADER = (1, 2, 3)
_LABELS = {3: "codex.event", 4: "codex.message_missing", 5: "codex.message_multiple"}


def _signature(function, ctypes):
    arguments = getattr(function, "argtypes", None)
    return (
        ctypes is not None
        and type(arguments) in (list, tuple)
        and len(arguments) == 3
        and all(actual is ctypes.c_int64 for actual in arguments)
        and getattr(function, "restype", None) is ctypes.c_int64
    )


def scan(events, tag):
    """Return legacy packed tags, message count and valid interior count."""
    return _scan(events, tag, compact=False)


def _scan(events, tag, compact):
    """Scan the interior, using True for a compact single-message result.

    Stop at the first interior tag other than reasoning (5) or agent message
    (6). Only a fully valid interior with exactly one message produces packed
    tags or the internal True marker. Completion is indicated by valid interior
    count == len(events) - 3. Only route enables compact results.
    """
    size = len(events)
    messages = 0
    message_position = 0
    for index in range(2, size - 1):
        value = tag(events[index], index, size)
        if value == 6:
            messages += 1
            if messages == 1:
                message_position = index
        elif value != 5:
            return None, messages, index - 2
    packed = None
    if messages == 1:
        if compact:
            return True, messages, size - 3
        before = message_position - 2
        after = size - message_position - 2
        packed = b'\x01\x02' + b'\x05' * before + b'\x06' + b'\x05' * after + b'\x03'
    return packed, messages, size - 3


def route(events, native, reply_function, tag, full):
    """Return a checked label for an eligible completed reply, or None.

    Eligible replies are exact lists of 64..8192 events tagged thread.started,
    turn.started and turn.completed at the boundary. Loads native functions
    exactly once. A missing body export or original diagnostic keeps the full
    path, and one valid message keeps the original diagnostic and UUID path
    without calling the body export. Exceptions reach the caller's fallback.
    """
    size = len(events) if type(events) is list else 0
    if not _MIN_EVENTS <= size <= _MAX_EVENTS:
        return None
    if (tag(events[0], 0, size), tag(events[1], 1, size),
            tag(events[-1], size - 1, size)) != _HEADER:
        return None
    functions = native._load()
    if functions is None:
        return None
    function = functions.get(REPLY_BODY)
    if function is None or reply_function(functions) is None:
        return full(events, functions)
    packed, messages, valid = _scan(
        events, tag, compact=functions.get("ccc_reply_thread") is not None)
    if valid == size - 3 and messages == 1:
        return full(events, functions, packed)
    if not _signature(function, native._ctypes):
        return None
    expected = 3 if valid != size - 3 else 4 if messages == 0 else 5
    result = function(size - 3, valid - messages, messages)
    if type(result) is not int or result != expected:
        return None
    return _LABELS[result]
