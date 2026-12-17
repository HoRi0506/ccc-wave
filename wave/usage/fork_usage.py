"""Report only the new Codex turn on worker forks."""

from collections import OrderedDict
import hashlib
import json
import threading
import time

_FIELDS = ('input_tokens', 'cached_input_tokens', 'output_tokens')
_parents = OrderedDict()
_lock = threading.Lock()


def _reject_constant(value):
    raise ValueError('Invalid JSON constant')


def _counts(raw):
    if not isinstance(raw, bytes):
        return None
    result = None
    completed = 0
    try:
        for line in raw.split(b'\n'):
            line = line.decode('utf-8')
            if not line.strip():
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
        delta = tuple(child - base for child, base in zip(counts, previous[1]))
        if delta[0] <= 0 or delta[2] <= 0 or not 0 <= delta[1] <= delta[0]:
            return None
        event = dict(type='turn.completed', usage=dict(zip(_FIELDS, delta)))
        return json.dumps(event, separators=(',', ':')).encode('utf-8')
