"""Optional native dispatch decisions with equivalent Python fallback."""
import logging

import dispatch_rules

_LOG = logging.getLogger(__name__)


def decision(phase, flags, retry):
    """Return a phase action, or -1 for invalid arguments; import native lazily."""
    if (not all(type(value) is int for value in (phase, flags, retry))
            or phase not in (0, 1) or retry not in (0, 1)
            or not 0 <= flags <= (15 if phase == 0 else 3)):
        return -1
    action = dispatch_rules.state(phase, flags, retry)
    if action is not None:
        return action
    domain = (0, 1, 2, 3, 4) if phase == 0 else (0, 2, 3)
    try:
        import native_metrics
        result = native_metrics.call('ccc_dispatch_state', phase, flags, retry)
    except Exception as error:
        # The native implementation is optional; retain the Python policy.
        _LOG.debug('native dispatch state unavailable: %s', type(error).__name__)
    else:
        if type(result) is int and result in domain:
            return result
        if result is not None:
            _LOG.debug('native dispatch state returned an invalid action')
    if phase == 1:
        return 2 if flags & 2 else 3 if flags & 1 else 0
    if flags & 1:
        return 3
    if flags & 2:
        return 2
    if flags & 4:
        return 1
    if flags & 8:
        return 4 if retry else 1
    return 0
