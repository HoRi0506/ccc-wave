"""Reuse decoded responses within a synchronous, thread-owned scope."""

from contextlib import contextmanager
from contextvars import ContextVar
from threading import current_thread

try:
    if __package__:
        from . import jsonl_lines as _jsonl_lines
    else:
        import jsonl_lines as _jsonl_lines
except Exception:  # optional accelerator; splitlines stays authoritative
    _jsonl_lines = None

try:
    if __package__:
        from . import message_phase as _message_phase
    else:
        import message_phase as _message_phase
except Exception:  # optional accelerator; legacy selection stays authoritative
    _message_phase = None

try:
    if __package__:
        from . import event_summary as _event_summary
    else:
        import event_summary as _event_summary
except Exception:  # optional accelerator; legacy filtering stays authoritative
    _event_summary = None


_MAX_INPUT_SIZE = 8 * 1024 * 1024
_NATIVE_MIN_SIZE = 32 * 1024
# Dispatch policy only (not an event limit): exact lists at or below this
# length use the legacy comprehension directly, skipping the native ABI.
_SHORT_TURNS_MAX = 16
_OBSERVED_TURNS_MAX = 64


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


def _native_line_ends(raw):
    """Validated native line ends for eligible bytes, else None (fallback)."""
    if _jsonl_lines is None or type(raw) is not bytes:
        return None
    if not _NATIVE_MIN_SIZE <= len(raw) <= _MAX_INPUT_SIZE:
        return None
    try:
        return _jsonl_lines.line_ends(raw)
    except Exception:
        return None


def decode(raw, decoder, lines=False):
    """Decode normally, reusing only an eligible exact scoped match."""
    holder = _active_holder()
    line_mode = bool(lines)
    cacheable = type(raw) is bytes and 1 <= len(raw) <= _MAX_INPUT_SIZE
    if holder is not None:
        if cacheable and holder.matches(raw, decoder, line_mode):
            return holder.result
        holder.clear()

    if not line_mode:
        result = decoder(raw)
    else:
        ends = _native_line_ends(raw)
        if ends is None:
            result = [decoder(line) for line in raw.splitlines()]
        else:
            result = _jsonl_lines.decode_ends(raw, decoder, ends)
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


def select_messages(frames, legacy):
    """Use optional checked phase selection without changing JSON decoding."""
    if _message_phase is not None:
        return _message_phase.select_messages(frames, legacy)
    return legacy(frames)


def select_turns(events):
    """Filter completed turns using an optional checked native index.

    Short exact lists skip the native call; everything else keeps the former
    delegation. No caching: each call reads the current events.
    """
    if type(events) is list and len(events) <= _SHORT_TURNS_MAX:
        return [e for e in events if e.get('type') == 'turn.completed']
    if _event_summary is not None:
        return _event_summary.select_turns(events)
    return [e for e in events if e.get('type') == 'turn.completed']


def select_observed_turns(events):
    """Use the observer comprehension for exact lists of 17 through 64 rows."""
    if type(events) is list and _SHORT_TURNS_MAX < len(events) <= _OBSERVED_TURNS_MAX:
        return [e for e in events if e.get('type') == 'turn.completed']
    return select_turns(events)


def diagnose(rows, legacy):
    """Classify an already rejected response, preserving legacy errors."""
    code = None
    if _event_summary is not None:
        try:
            code = _event_summary.diagnose(rows)
        except Exception:
            # An absent or failing optional helper cannot replace legacy errors.
            pass
    if code is not None:
        return code
    return legacy(rows)
