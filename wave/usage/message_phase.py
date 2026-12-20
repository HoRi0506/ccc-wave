"""Optional native message-phase selection, checked against Python semantics."""

from array import array
import itertools

_EXPORT = "ccc_message_phase"
_MASK_EXPORT = "ccc_phase_drop_mask"
_SPAN_EXPORT = "ccc_phase_span"
_UNAVAILABLE = object()
_MAX_MESSAGES = 8192
_MASK_FRAMES = 63
_NONMESSAGE = 4
_COMMENTARY = bytes([1])
_FINAL = bytes([2])
_SPAN_KEEP = bytes(0 if tag == 1 else 1 for tag in range(256))
_LIST_INDICES = 64
_UINT16_FRAMES = 65536
_CHUNK = 1024


def _phase_filter():
    try:
        if __package__:
            from . import phase_filter
        else:
            import phase_filter
    except ImportError:
        return None
    return phase_filter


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
        functions.pop(_MASK_EXPORT, None)
    try:
        _bind_export(library, functions, ctypes, _SPAN_EXPORT)
    except Exception:
        functions.pop(_SPAN_EXPORT, None)
    helper = _phase_filter()
    if helper is not None:
        helper.bind(library, functions, ctypes)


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
    if function is None or not _signed(function, ctypes):
        return None
    return function(tags, len(tags))


def _copy_span(kept, frames, start, stop):
    """Append frames[start:stop] using slices of at most _CHUNK references."""
    start, stop, _ = slice(start, stop).indices(len(frames))
    for begin in range(start, stop, _CHUNK):
        kept += frames[begin:min(begin + _CHUNK, stop)]


def _retain(frames, dropped):
    """Return a new list of frames outside the ascending dropped indices."""
    kept, start = [], 0
    for index in dropped:
        if start < index:
            if index - start <= _CHUNK:
                kept += frames[start:index]
            else:
                _copy_span(kept, frames, start, index)
        start = index + 1
    if len(frames) - start <= _CHUNK:
        kept += frames[start:]
    else:
        _copy_span(kept, frames, start, None)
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


def _drop_span(frames, indices, packed, function, ctypes):
    """Validate a physical commentary span before retaining its complement."""
    if not _signed(function, ctypes):
        return _UNAVAILABLE
    physical = bytearray([_NONMESSAGE]) * len(frames)
    for index, tag in zip(indices, packed):
        physical[index] = tag
    expected = 0
    if indices[-2] - indices[0] == len(indices) - 2:
        expected = (indices[0] << 32) | (indices[-2] + 1)
    status = function(bytes(physical), len(physical))
    if type(status) is not int or status != expected:
        return _UNAVAILABLE
    if status == 0:
        return list(itertools.compress(frames, physical.translate(_SPAN_KEEP)))
    kept = []
    _copy_span(kept, frames, 0, status >> 32)
    _copy_span(kept, frames, status & 0xffffffff, None)
    return kept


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
            return _UNAVAILABLE
        count += 1
        add_index(index)
        if count == _LIST_INDICES:
            code = "H" if (length := len(frames)) <= _UINT16_FRAMES else ("I" if length <= 4294967296 else "Q")
            indices = array(code, indices)
            add_index = indices.append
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
        del tags, add_tag
        expected = -2
        if packed.count(0) == count:
            expected = 0
        elif packed[-1] == 2 and packed.count(1, 0, count - 1) == count - 1:
            expected = count
        ctypes, functions = _native()
        dense = count >= _LIST_INDICES and count * 4 >= len(frames)
        if (expected == count and count >= _LIST_INDICES and len(frames) <= _UINT16_FRAMES
                and (dense or indices[-2] - indices[0] == count - 2
                     or (count >= 256 and len(frames) <= 5 * count))):
            helper = _phase_filter()
            if helper is not None:
                selected = helper.select(frames, indices, functions, ctypes, _copy_span, _UNAVAILABLE)
                if selected is not NotImplemented:
                    return selected
            if dense:
                span = functions.get(_SPAN_EXPORT) if functions is not None else None
                if span is not None:
                    return _drop_span(frames, indices, packed, span, ctypes)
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
    if (4 <= count < _LIST_INDICES and len(frames) <= _UINT16_FRAMES
            and indices[-2] - indices[0] == count - 2):
        start, stop = indices[0], indices[-2] + 1
        if start <= _CHUNK and len(frames) - stop <= _CHUNK:
            return frames[:start] + frames[stop:]
        kept = []
        _copy_span(kept, frames, 0, start)
        _copy_span(kept, frames, stop, None)
        return kept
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
