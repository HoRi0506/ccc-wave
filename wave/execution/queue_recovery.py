"""Pure classification of queue recovery state.

Host handles locks, ticket and plan validation and execution outside this module.
"""


def _is_exact_bool(value):
    return type(value) is bool


def classify(pending, owned, admitted, matches):
    """Return a recovery state string by the first matching rule.

    1. any non-exact bool argument, or matches is False -> 'hold'
    2. admitted is True -> 'admitted'
    3. pending is False -> 'removed'
    4. owned is True -> 'waiting'
    5. otherwise -> 'recoverable'
    """
    args = (pending, owned, admitted, matches)
    if not all(_is_exact_bool(arg) for arg in args) or matches is False:
        return 'hold'
    if admitted is True:
        return 'admitted'
    if pending is False:
        return 'removed'
    if owned is True:
        return 'waiting'
    return 'recoverable'
