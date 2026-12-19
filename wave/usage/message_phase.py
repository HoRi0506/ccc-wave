"""Optional native message-phase selection, checked against Python semantics."""

_EXPORT = "ccc_message_phase"
_UNAVAILABLE = object()
_MAX_MESSAGES = 8192
_COMMENTARY = bytes([1])
_FINAL = bytes([2])


def bind(library, functions, ctypes):
    """Bind the optional ABI v1 export independently of other extensions."""
    function = getattr(library, _EXPORT, None)
    if function is not None:
        function.argtypes = [ctypes.c_char_p, ctypes.c_int64]
        function.restype = ctypes.c_int64
        functions[_EXPORT] = function


def _native_status(tags):
    if __package__:
        from . import native_metrics
    else:
        import native_metrics
    ctypes = native_metrics._ctypes
    if ctypes is None:
        return None
    functions = native_metrics._load()
    function = functions.get(_EXPORT) if functions is not None else None
    if function is None:
        return None
    if (function.argtypes != [ctypes.c_char_p, ctypes.c_int64]
            or function.restype is not ctypes.c_int64):
        return None
    return function(tags, len(tags))


def _select(frames):
    if type(frames) is not list:
        return _UNAVAILABLE
    indices, tags = [], bytearray()
    add_index, add_tag = indices.append, tags.append
    last = len(frames) - 1
    count = 0
    for index, frame in enumerate(frames):
        if type(frame) is not dict:
            continue
        item = frame.get("item")
        if type(item) is not dict or item.get("type") != "agent_message":
            continue
        if count == _MAX_MESSAGES:
            # Bound accumulation: oversized inputs use the legacy path.
            return _UNAVAILABLE
        count += 1
        add_index(index)
        if "phase" not in item:
            add_tag(0)
            continue
        phase = item["phase"]
        tag = 3
        if (2 <= index < last
                and frame.get("type") == "item.completed"
                and type(item.get("text")) is str
                and type(phase) is str):
            if phase == "commentary":
                tag = 1
            elif phase == "final_answer":
                tag = 2
        add_tag(tag)
    if not count:
        return frames
    packed = bytes(tags)
    if packed == bytes(count):
        expected = 0
    elif packed == _COMMENTARY * (count - 1) + _FINAL:
        expected = count
    else:
        expected = -2
    status = _native_status(packed)
    # A native result is usable only after independently checking every tag.
    if type(status) is not int or status != expected:
        return _UNAVAILABLE
    if status == 0:
        return frames
    if status == -2:
        return None
    if count == 1:
        return frames[:]
    removed = set(indices[:-1])
    return [frame for index, frame in enumerate(frames) if index not in removed]


def select_messages(frames, legacy):
    """Select validated final messages, or invoke the authoritative fallback once."""
    try:
        result = _select(frames)
    except Exception:
        # Optional loading, binding and invocation failures use the legacy path.
        result = _UNAVAILABLE
    if result is _UNAVAILABLE:
        return legacy(frames)
    return result
