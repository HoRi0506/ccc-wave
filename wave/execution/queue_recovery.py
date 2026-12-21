"""Pure classification of queue recovery state.

Host handles locks, ticket and plan validation and execution outside this module.
The optional native result is advisory and never overrides the Python decision.
"""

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
    args = (pending, owned, admitted, matches)
    if not all(_is_exact_bool(arg) for arg in args):
        return 'hold'
    native = _native_state(*args)
    expected = _decide(*args)
    return native if native == expected else expected
