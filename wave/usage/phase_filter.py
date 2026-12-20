"""Optional native filtering of validated, native-endian uint16 indices."""

from array import array
import itertools

_INDICES_EXPORT = "ccc_phase_indices"
_KEEP_EXPORT = "ccc_phase_keep"
_PRESIZE_MIN_DROPPED = 255
_PRESIZE_MIN_FRAMES = 1024


class _KeptFrames:
    """Sized view over a validated keep mask so list() preallocates exactly.

    Only built after the mask holds exactly len(mask) - dropped ones and
    dropped zeros, so the reported length equals the compressed length.
    """

    __slots__ = ("_frames", "_mask", "_count")

    def __init__(self, frames, mask, dropped):
        self._frames = frames
        self._mask = mask
        self._count = len(mask) - dropped

    def __len__(self):
        return self._count

    def __iter__(self):
        return itertools.compress(self._frames, self._mask)


def bind(library, functions, ctypes):
    """Bind each optional export without disabling its independent sibling."""
    for name in (_INDICES_EXPORT, _KEEP_EXPORT):
        try:
            function = getattr(library, name, None)
            if function is None:
                continue
            arguments = [ctypes.c_char_p, ctypes.c_int64, ctypes.c_int64]
            if name == _KEEP_EXPORT:
                arguments.append(ctypes.c_void_p)
            function.argtypes = arguments
            function.restype = ctypes.c_int64
            functions[name] = function
        except Exception:
            # Failed optional bindings remain absent so older exports can run.
            functions.pop(name, None)


def _signed(function, ctypes, keep):
    arguments = [ctypes.c_char_p, ctypes.c_int64, ctypes.c_int64]
    if keep:
        arguments.append(ctypes.c_void_p)
    return function.argtypes == arguments and function.restype is ctypes.c_int64


def select(frames, indices, functions, ctypes, copy_span, unavailable):
    """Return NotImplemented only when the older native paths should run.

    The caller validates the commentary chain and handles invocation exceptions
    through its authoritative fallback. An applicable but invalid export returns
    that caller's unavailable sentinel, preventing a second native invocation.
    """
    if (type(indices) is not array or indices.typecode != "H"
            or indices.itemsize != 2):
        return NotImplemented
    contiguous = indices[-2] - indices[0] == len(indices) - 2
    name = _INDICES_EXPORT if contiguous else _KEEP_EXPORT
    function = functions.get(name) if functions is not None else None
    if function is None:
        return NotImplemented
    if not _signed(function, ctypes, not contiguous):
        return unavailable
    packed = indices.tobytes()
    if contiguous:
        expected = (indices[0] << 32) | (indices[-2] + 1)
        status = function(packed, len(packed), len(frames))
        if type(status) is not int or status != expected:
            return unavailable
        kept = []
        copy_span(kept, frames, 0, status >> 32)
        copy_span(kept, frames, status & 0xffffffff, None)
        return kept
    buf = bytearray(len(frames))
    address = ctypes.addressof(ctypes.c_ubyte.from_buffer(buf))
    status = function(packed, len(packed), len(frames), address)
    del packed
    dropped = len(indices) - 1
    if type(status) is not int or status != dropped:
        return unavailable
    valid = (buf.count(0) == dropped
             and buf.count(1) == len(frames) - dropped
             and not any(map(buf.__getitem__, itertools.islice(indices, dropped))))
    if not valid:
        return unavailable
    if (type(frames) is list and dropped >= _PRESIZE_MIN_DROPPED
            and len(frames) >= _PRESIZE_MIN_FRAMES):
        return list(_KeptFrames(frames, buf, dropped))
    return list(itertools.compress(frames, buf))
