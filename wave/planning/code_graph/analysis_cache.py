"""Process-local LRU of lexical rows; callers retain all source validation.

Only immutable symbol tuples, reference frozensets and boolean uncertainty are
cached. Source text is never retained. Keys retain session, canonical root,
exact name, digest and analyzer identity; analyzers must also be hashable.

The byte limit is an estimate, not an RSS guarantee. sys.getsizeof recursively
counts built-in containers and their contents, including keys and row records.
Each entry additionally pays the full allocation of a singleton OrderedDict,
conservatively accounting for mapping overhead. Shared objects are counted
again for each entry. Opaque session/analyzer objects are counted shallowly;
their external object graphs, allocator overhead and fixed module storage are
outside this estimate. No source text or persistent state is stored.
"""
from collections import OrderedDict, namedtuple
from itertools import islice
import sys
from threading import RLock

import graph_policy


_MAX_ENTRIES = 256
_MAX_BYTES = 8 * 1024 * 1024
_ENTRY_OVERHEAD = sys.getsizeof(OrderedDict(((None, None),)))
_ROWS = OrderedDict()
_LOCK = RLock()
_retained_bytes = 0
_generation = 0
CacheInfo = namedtuple('CacheInfo', 'entries estimated_bytes')


class _AnalyzerKey:
    """Retain the callable so its identity cannot be recycled while cached."""

    __slots__ = ('_analyzer',)

    def __init__(self, analyzer):
        self._analyzer = analyzer

    def __hash__(self):
        return id(self._analyzer)

    def __eq__(self, other):
        return isinstance(other, _AnalyzerKey) and self._analyzer is other._analyzer


def _size(value, seen):
    identity = id(value)
    if identity in seen:
        return 0
    seen.add(identity)
    total = sys.getsizeof(value)
    if isinstance(value, _AnalyzerKey):
        total += _size(value._analyzer, seen)
    elif isinstance(value, dict):
        total += sum(_size(k, seen) + _size(v, seen) for k, v in value.items())
    elif isinstance(value, (tuple, list, set, frozenset)):
        total += sum(_size(item, seen) for item in value)
    return total


def clear_cache():
    """Drop all rows, including pending insertions from pre-clear misses."""
    global _retained_bytes, _generation
    with _LOCK:
        _ROWS.clear()
        _retained_bytes = 0
        _generation += 1


def cache_info():
    """Return an immutable snapshot of retained entry count and byte estimate."""
    with _LOCK:
        return CacheInfo(len(_ROWS), _retained_bytes)


def analyze_cached(session_id, root, name, digest, analyzer, text):
    """Analyze already-verified, decoded text, reusing only a lexical row.

    None sessions and unhashable sessions/analyzers bypass caching. Analyzer
    exceptions propagate and never create entries. Concurrent misses may both
    analyze; the lock protects only cache bookkeeping, never analyzer execution.
    """
    global _retained_bytes
    if session_id is None:
        return analyzer(name, text)
    try:
        hash(session_id)
        hash(analyzer)
    except TypeError:
        return analyzer(name, text)
    key = (session_id, str(root), name, digest, _AnalyzerKey(analyzer))
    with _LOCK:
        cached = _ROWS.get(key)
        if cached is not None:
            _ROWS.move_to_end(key)
            return cached[0]
        generation = _generation

    symbols, refs, uncertain = analyzer(name, text)
    row = (tuple(symbols), frozenset(refs), bool(uncertain))
    weight = _ENTRY_OVERHEAD + _size((key, (row, 0)), set())
    if weight > _MAX_BYTES or _MAX_ENTRIES <= 0:
        return row

    with _LOCK:
        if generation != _generation:
            return row
        previous = _ROWS.pop(key, None)
        if previous is not None:
            _retained_bytes -= previous[1]
        while _ROWS and (len(_ROWS) >= _MAX_ENTRIES
                         or _retained_bytes + weight > _MAX_BYTES):
            if (len(_ROWS) <= _MAX_ENTRIES
                    and _retained_bytes + weight <= _MAX_BYTES):
                # Only the entry limit is hit, so any one eviction suffices.
                _, (_, evicted_weight) = _ROWS.popitem(last=False)
                _retained_bytes -= evicted_weight
                break

            oldest_weight = next(iter(_ROWS.values()))[1]
            if (len(_ROWS) <= _MAX_ENTRIES
                    and _retained_bytes - oldest_weight + weight <= _MAX_BYTES):
                _ROWS.popitem(last=False)
                _retained_bytes -= oldest_weight
                break

            weights = [record[1] for record in islice(_ROWS.values(), 128)]
            rest_count = len(_ROWS) - len(weights)
            rest_bytes = _retained_bytes - sum(weights)
            # Reserve the incoming row and all rows outside this oldest batch.
            # A negative residual budget requires dropping the entire batch;
            # positive entry weights make a zero byte budget equivalent here.
            count = graph_policy.eviction_count(
                max(0, _MAX_ENTRIES - 1 - rest_count),
                max(0, _MAX_BYTES - weight - rest_bytes),
                weights,
            )
            if count is None:
                while _ROWS and (len(_ROWS) >= _MAX_ENTRIES
                                 or _retained_bytes + weight > _MAX_BYTES):
                    _, (_, evicted_weight) = _ROWS.popitem(last=False)
                    _retained_bytes -= evicted_weight
                break
            for _ in range(count):
                _, (_, evicted_weight) = _ROWS.popitem(last=False)
                _retained_bytes -= evicted_weight
        _ROWS[key] = (row, weight)
        _retained_bytes += weight
    return row
