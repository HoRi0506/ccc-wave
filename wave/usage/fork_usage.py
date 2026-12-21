"""Report only the new Codex turn on worker forks."""

from collections import OrderedDict
import contextlib
import contextvars
import hashlib
import json
import threading
import time

try:
    import native_metrics
except ImportError:
    native_metrics = None

try:
    import fork_json
except ImportError:
    fork_json = None

_FIELDS = ('input_tokens', 'cached_input_tokens', 'output_tokens')
_I64_MAX = 2 ** 63 - 1
_parents = OrderedDict()
_lock = threading.Lock()
_observed = contextvars.ContextVar('fork_usage_observed', default=None)


@contextlib.contextmanager
def observe_counts():
    """Yield a dict of fixed label to call count for this context only.

    Labels: native_success, unavailable, unsupported_type, size,
    native_exception, native_declined. Inputs and errors are never stored.
    """
    counters = {}
    token = _observed.set(counters)
    try:
        yield counters
    finally:
        _observed.reset(token)


def _observe(label):
    """Count one final native outcome when observation is on."""
    try:
        counters = _observed.get()
        if counters is None:
            return
        previous = counters.get(label, 0)
        if type(previous) is int:
            counters[label] = previous + 1
    except Exception:
        # Diagnostics only: a broken counter must not change usage results.
        pass


def _reject_constant(value):
    raise ValueError('Invalid JSON constant')


def _iter_lines(raw):
    """Yield LF-delimited slices, viewing lines of at least 32768 bytes."""
    view = memoryview(raw)
    start = 0
    while True:
        end = raw.find(b'\n', start)
        last = end < 0
        if last:
            end = len(raw)
        yield view[start:end] if end - start >= 32768 else raw[start:end]
        if last:
            return
        start = end + 1


def _python_counts(raw):
    if not isinstance(raw, bytes):
        return None
    exact = type(raw) is bytes
    result = None
    completed = 0
    try:
        for line in (_iter_lines(raw)
                     if exact and len(raw) >= 32768
                     else raw.split(b'\n')):
            event = usage = None
            line = (str(line, 'utf-8')
                    if exact and type(line) is memoryview
                    else line.decode('utf-8'))
            if exact:
                if not line or line.isspace():
                    continue
            elif not line.strip():
                continue
            event = json.loads(line, parse_constant=_reject_constant)
            if type(event) is not dict or event.get('type') != 'turn.completed':
                continue
            completed += 1
            if completed != 1:
                return None
            usage = event.get('usage')
            if type(usage) is not dict:
                return None
            result = tuple(usage.get(key) for key in _FIELDS)
            if any(type(value) is not int or value < 0 for value in result):
                return None
            if result[1] > result[0]:
                return None
    except (UnicodeError, ValueError, TypeError, OverflowError, RecursionError):
        return None
    return result if completed == 1 else None


def _native_counts(raw):
    """Validated ccc_fork_json counters for exact bytes, else None (replay)."""
    if native_metrics is None or fork_json is None:
        _observe('unavailable')
        return None
    if type(raw) is not bytes:
        _observe('unsupported_type')
        return None
    if not 1 <= len(raw) <= fork_json.MAX_BYTES:
        _observe('size')
        return None
    try:
        counts = fork_json.counts(native_metrics._load(), raw)
    except Exception:
        _observe('native_exception')
        return None
    _observe('native_declined' if counts is None else 'native_success')
    return counts


def _counts(raw):
    counts = _native_counts(raw)
    return counts if counts is not None else _python_counts(raw)


def _valid_delta(delta):
    return (all(type(value) is int for value in delta)
            and delta[0] > 0 and delta[2] > 0
            and 0 <= delta[1] <= delta[0])


def _delta(parent, child):
    if native_metrics is not None and all(
            type(value) is int and 0 <= value <= _I64_MAX
            for value in parent + child):
        try:
            proposed = tuple(native_metrics.call(
                'ccc_fork_delta', *parent, *child, index) for index in range(3))
            if (_valid_delta(proposed)
                    and tuple(base + change for base, change
                              in zip(parent, proposed)) == child):
                return proposed
        except Exception:
            pass
    delta = tuple(value - base for value, base in zip(child, parent))
    return delta if _valid_delta(delta) else None


def incremental(raw, session, parent):
    """Consume one parent baseline and return only validated turn counters."""
    identity = session if parent is None else parent
    key = hashlib.sha256(identity.encode('utf-8')).hexdigest()
    with _lock:
        now = time.monotonic()
        for old_key, (created, _) in list(_parents.items()):
            if now - created >= 900:
                del _parents[old_key]
        previous = _parents.pop(key, None)
        counts = _counts(raw)
        if counts is None:
            return None
        if parent is None:
            _parents[key] = (now, counts)
            if len(_parents) > 64:
                _parents.popitem(last=False)
            return raw
        if previous is None:
            return None
        delta = _delta(previous[1], counts)
        if delta is None:
            return None
        event = dict(type='turn.completed', usage=dict(zip(_FIELDS, delta)))
        return json.dumps(event, separators=(',', ':')).encode('utf-8')
