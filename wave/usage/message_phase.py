"""Optional native message-phase selection, checked against Python semantics."""

_EXPORT = "ccc_message_phase"
_MASK_EXPORT = "ccc_phase_drop_mask"
_UNAVAILABLE = object()
_MAX_MESSAGES = 8192
_MASK_FRAMES = 63
_NONMESSAGE = 4
_COMMENTARY = bytes([1])
_FINAL = bytes([2])


def _bind_export(library, functions, ctypes, name):
    function = getattr(library, name, None)
    if function is not None:
        function.argtypes = [ctypes.c_char_p, ctypes.c_int64]
        function.restype = ctypes.c_int64
        functions[name] = function


def bind(library, functions, ctypes):
    """Bind the optional ABI v1 exports independently of other extensions."""
    _bind_export(library, functions, ctypes, _EXPORT)
    try:
        _bind_export(library, functions, ctypes, _MASK_EXPORT)
    except Exception:
        # The drop mask is optional; a broken export keeps the ABI v1 path.
        functions.pop(_MASK_EXPORT, None)


def _native():
    if __package__:
        from . import native_metrics
    else:
        import native_metrics
    ctypes = native_metrics._ctypes
    if ctypes is None:
        return None, None
    return ctypes, native_metrics._load()


def _signed(function, ctypes):
    return (function.argtypes == [ctypes.c_char_p, ctypes.c_int64]
            and function.restype is ctypes.c_int64)


def _native_status(tags, ctypes=_UNAVAILABLE, functions=None):
    if ctypes is _UNAVAILABLE:
        if __package__:
            from . import native_metrics
        else:
            import native_metrics
        ctypes = native_metrics._ctypes
        if ctypes is None:
            return None
        functions = native_metrics._load()
    function = functions.get(_EXPORT) if functions is not None else None
    if (function is None
            or function.argtypes != [ctypes.c_char_p, ctypes.c_int64]
            or function.restype is not ctypes.c_int64):
        return None
    return function(tags, len(tags))


def _retain(frames, dropped):
    """Return a new list of frames outside the ascending dropped indices."""
    kept, start = [], 0
    for index in dropped:
        if start < index:
            kept += frames[start:index]
        start = index + 1
    kept += frames[start:]
    return kept


def _drop_commentary(frames, indices, tags, function, ctypes):
    """Apply the drop mask to an already validated commentary chain."""
    if not _signed(function, ctypes):
        return _UNAVAILABLE
    physical = bytearray([_NONMESSAGE]) * len(frames)
    for index, tag in zip(indices, tags):
        physical[index] = tag
    dropped = indices[:-1]
    expected = 0
    for index in dropped:
        expected |= 1 << index
    status = function(bytes(physical), len(physical))
    # The mask is usable only when it equals the independently derived bits.
    if type(status) is not int or status != expected:
        return _UNAVAILABLE
    return _retain(frames, dropped)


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
    if count == 1:
        tag = tags[0]
        expected = 0 if tag == 0 else 1 if tag == 2 else -2
        status = _native_status(packed)
    else:
        if packed == bytes(count):
            expected = 0
        elif packed == _COMMENTARY * (count - 1) + _FINAL:
            expected = count
        else:
            expected = -2
        ctypes, functions = _native()
        if (32 <= len(frames) <= _MASK_FRAMES
                and 2 <= count <= 3 and expected == count):
            mask = functions.get(_MASK_EXPORT) if functions is not None else None
            if mask is not None:
                return _drop_commentary(frames, indices, packed, mask, ctypes)
        status = _native_status(packed, ctypes, functions)
    # A native result is usable only after independently checking every tag.
    if type(status) is not int or status != expected:
        return _UNAVAILABLE
    if status == 0:
        return frames
    if status == -2:
        return None
    if count == 1:
        return frames[:]
    return _retain(frames, indices[:-1])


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
