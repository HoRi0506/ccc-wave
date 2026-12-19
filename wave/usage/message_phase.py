"""Optional native message-phase selection, checked against Python semantics."""

_EXPORT = "ccc_message_phase"
_UNAVAILABLE = object()
_MAX_MESSAGES = 8192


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
    indices, tags = [], []
    for index, frame in enumerate(frames):
        if type(frame) is not dict:
            continue
        item = frame.get("item")
        if type(item) is not dict or item.get("type") != "agent_message":
            continue
        indices.append(index)
        tag = 0
        if "phase" in item:
            phase = item["phase"]
            tag = 3
            if (2 <= index < len(frames) - 1
                    and frame.get("type") == "item.completed"
                    and type(item.get("text")) is str
                    and type(phase) is str):
                if phase == "commentary":
                    tag = 1
                elif phase == "final_answer":
                    tag = 2
        tags.append(tag)
    if not tags:
        return frames
    if len(tags) > _MAX_MESSAGES:
        return _UNAVAILABLE
    if all(tag == 0 for tag in tags):
        expected = 0
    elif tags[-1] == 2 and all(tag == 1 for tag in tags[:-1]):
        expected = len(tags)
    else:
        expected = -2
    status = _native_status(bytes(tags))
    # A native result is usable only after independently checking every tag.
    if type(status) is not int or status != expected:
        return _UNAVAILABLE
    if status == 0:
        return frames
    if status == -2:
        return None
    removed = {index for index, tag in zip(indices, tags) if tag == 1}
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
