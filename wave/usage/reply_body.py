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
    # Public None callbacks must still fail only when an interior is visited.
    callback = (lambda *args: tag(*args)) if tag is None else tag
    return _scan(events, callback, compact=False)


def _scan(events, tag, compact):
    """Scan once, stopping at the first invalid interior event.

    A None tag selects the generated interior classifier for internal callers.
    Compact single-message results use True; public scans retain packed tags.
    The valid count uses the current length, including after header callbacks.
    """
    size = len(events)
    messages = 0
    message_position = 0
    for index in range(2, size - 1):
        value = (_interior_tag(events[index]) if tag is None
                 else tag(events[index], index, size))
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
        packed = _pack_single(message_position - 2,
                              size - message_position - 2)
    return packed, messages, size - 3


def route(events, native, reply_function, tag, full):
    """Validate public inputs and headers before routing with legacy callbacks."""
    size = len(events) if type(events) is list else 0
    if not _MIN_EVENTS <= size <= _MAX_EVENTS:
        return None
    if (tag(events[0], 0, size), tag(events[1], 1, size),
            tag(events[-1], size - 1, size)) != _HEADER:
        return None
    return _route_body(events, native, reply_function, tag, full, size)


def _route_completed(events, native, reply_function, tag, full):
    """Route boundaries already checked with the original tag and exact types."""
    return _route_body(events, native, reply_function, tag, full,
                       len(events), completed=True)


def _route_body(events, native, reply_function, tag, full, size, completed=False):
    functions = native._load()
    if functions is None:
        return None
    function = functions.get(REPLY_BODY)
    if function is None or reply_function(functions) is None:
        return full(events, functions)
    packed, messages, valid = _scan(
        events, None if completed else tag,
        compact=functions.get("ccc_reply_thread") is not None)
    if valid == size - 3 and messages == 1:
        return full(events, functions, packed)
    if not _signature(function, native._ctypes):
        return None
    expected = 3 if valid != size - 3 else 4 if messages == 0 else 5
    result = function(size - 3, valid - messages, messages)
    if type(result) is not int or result != expected:
        return None
    return _LABELS[result]


# BEGIN PACKING RULES by src/usage/packing_rules.rs; do not edit.
_PACK_BLOCK = b'\x05' * 1024


def _pack_single(before, after):
    """Return legacy single-message tags with shared blocks."""
    total = before + after + 4
    if not 2048 <= total <= 8192:
        return b''.join((b'\x01\x02', b'\x05' * before, b'\x06',
                         b'\x05' * after, b'\x03'))
    parts = [b'\x01\x02']
    parts.extend((_PACK_BLOCK,) * (before // 1024))
    parts.append(_PACK_BLOCK[:before % 1024])
    parts.append(b'\x06')
    parts.extend((_PACK_BLOCK,) * (after // 1024))
    parts.append(_PACK_BLOCK[:after % 1024])
    parts.append(b'\x03')
    return b''.join(parts)
# END PACKING RULES


# BEGIN EVENT RULES by src/usage/event_rules.rs; do not edit.
def _interior_tag(event):
    """Return 5 reasoning, 6 message, 7 other or 0 non-dict."""
    if type(event) is not dict:
        return 0
    kind = event.get('type')
    item = event.get('item')
    if type(item) is dict:
        if item.get('type') == 'reasoning' and kind in (
            'item.started',
            'item.updated',
            'item.completed',
        ):
            return 5
        if (item.get('type') == 'agent_message' and 'text' in item
                and kind == 'item.completed'):
            return 6
    return 7
# END EVENT RULES
