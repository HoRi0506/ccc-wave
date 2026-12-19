"""Reuse decoded responses within a synchronous, thread-owned scope."""

from contextlib import contextmanager
from contextvars import ContextVar
from threading import current_thread


_MAX_INPUT_SIZE = 8 * 1024 * 1024


class _Holder:
    __slots__ = ("owner", "closed", "raw", "decoder", "lines", "result")

    def __init__(self):
        self.owner = current_thread()
        self.closed = False
        self.clear()

    def clear(self):
        self.raw = None
        self.decoder = None
        self.lines = False
        self.result = None

    def matches(self, raw, decoder, lines):
        return (
            self.raw is not None
            and self.raw is raw
            and self.decoder is decoder
            and self.lines is lines
        )


_current = ContextVar("response_decode_scope", default=None)


def _active_holder():
    holder = _current.get()
    if holder is None or holder.closed or holder.owner is not current_thread():
        return None
    return holder


@contextmanager
def scope():
    """Create an independent cache and invalidate it before restoring context."""
    holder = _Holder()
    token = _current.set(holder)
    try:
        yield
    finally:
        if holder.owner is current_thread():
            holder.closed = True
            holder.clear()
        _current.reset(token)


def decode(raw, decoder, lines=False):
    """Decode normally, reusing only an eligible exact scoped match."""
    holder = _active_holder()
    line_mode = bool(lines)
    cacheable = type(raw) is bytes and 1 <= len(raw) <= _MAX_INPUT_SIZE
    if holder is not None:
        if cacheable and holder.matches(raw, decoder, line_mode):
            return holder.result
        holder.clear()

    result = (
        [decoder(line) for line in raw.splitlines()]
        if line_mode else decoder(raw)
    )
    if (
        holder is not None
        and cacheable
        and result is not None
        and _active_holder() is holder
    ):
        holder.raw = raw
        holder.decoder = decoder
        holder.lines = line_mode
        holder.result = result
    return result


def peek(raw, decoder):
    """Return an existing single-event hit without decoding or changing it."""
    holder = _active_holder()
    if holder is not None and holder.matches(raw, decoder, False):
        return holder.result
    return None
