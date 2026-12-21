"""Pure classification of queue recovery state.

Host handles locks, ticket and plan validation and execution outside this module.
The optional native result is advisory and never overrides the Python decision.
"""

from types import MappingProxyType as _MappingProxyType

try:
    from native_metrics import call as _native_call
except Exception:  # optional accelerator: any import failure means Python only
    _native_call = None

# Index is the ccc_queue_recovery return code.
_STATES = ('hold', 'admitted', 'removed', 'waiting', 'recoverable')


def _is_exact_bool(value):
    return type(value) is bool


def _decide(pending, owned, admitted, matches):
    """Apply the priority rules to arguments already known to be exact bools."""
    if matches is False:
        return 'hold'
    if admitted is True:
        return 'admitted'
    if pending is False:
        return 'removed'
    if owned is True:
        return 'waiting'
    return 'recoverable'


# Immutable Python expectations, computed once; native responses are never cached.
_EXPECTED_STATES = _MappingProxyType({
    (pending, owned, admitted, matches): _decide(pending, owned, admitted, matches)
    for pending in (False, True)
    for owned in (False, True)
    for admitted in (False, True)
    for matches in (False, True)
})


def _native_state(pending, owned, admitted, matches):
    """Return the native state string, or None when no valid code is available."""
    if _native_call is None:
        return None
    try:
        code = _native_call('ccc_queue_recovery', int(pending), int(owned),
                            int(admitted), int(matches))
    except Exception:  # native failure must not change the Python decision
        return None
    if type(code) is int and 0 <= code < len(_STATES):
        return _STATES[code]
    return None


def classify(pending, owned, admitted, matches):
    """Return a recovery state string by the first matching rule.

    1. any non-exact bool argument, or matches is False -> 'hold'
    2. admitted is True -> 'admitted'
    3. pending is False -> 'removed'
    4. owned is True -> 'waiting'
    5. otherwise -> 'recoverable'

    A native result is adopted only when it equals the Python decision.
    """
    if (type(pending) is not bool or type(owned) is not bool
            or type(admitted) is not bool or type(matches) is not bool):
        return 'hold'
    native = _native_state(pending, owned, admitted, matches)
    expected = _EXPECTED_STATES[(pending, owned, admitted, matches)]
    return native if native == expected else expected
