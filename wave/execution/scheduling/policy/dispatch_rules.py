"""Dispatch decisions from scoped native tables, scalar native calls, or Python fallback."""
from contextlib import contextmanager
from contextvars import ContextVar
import logging

_LOG = logging.getLogger(__name__)
_RULES = ContextVar('dispatch_rules', default=None)

# ABI 111, pinned independently from the scalar rules for validation and fallback.
# Bits 0..31: submit pairs by flags; 32..34: slot-only retry action.
# Bits 35..42: checkpoint pairs by flags; 43..58: end pairs, field 0xEDEC,
# indexed by error + 2 * stopped + 4 * unresolved. Higher bits must be zero.
_EXPECTED = 0x076F6564EDEDEDEC


@contextmanager
def scope(native_call=None):
    """Load once, mask any enclosing table, and restore it on every exit."""
    token = _RULES.set(None)
    try:
        try:
            if native_call is None:
                import native_metrics
                native_call = native_metrics.call
            word = native_call('ccc_dispatch_rules')
        except Exception as error:
            # Older exports and legacy injected callables can reject this key.
            _LOG.debug('native dispatch rules unavailable: %s', type(error).__name__)
        else:
            if type(word) is int and word == _EXPECTED:
                _RULES.set(word)
            elif word is None:
                _LOG.debug('native dispatch rules unavailable')
            else:
                _LOG.debug('native dispatch rules returned an invalid table')
        yield
    finally:
        _RULES.reset(token)


def decode_state(word, phase, flags, retry):
    """Decode validated dispatch arguments from an ABI word."""
    if phase == 1:
        return (word >> (35 + 2 * flags)) & 3
    if flags == 8 and retry == 1:
        return (word >> 32) & 7
    return (word >> (2 * flags)) & 3


def decode_terminal(word, error, stopped, unresolved):
    """Decode exact 0/1 terminal flags from an ABI word."""
    index = error + 2 * stopped + 4 * unresolved
    return (word >> (43 + 2 * index)) & 3


def state(phase, flags, retry):
    """Decode validated dispatch arguments, or None without an active table."""
    word = _RULES.get()
    return None if word is None else decode_state(word, phase, flags, retry)


def terminal(error, stopped, unresolved):
    """Decode exact 0/1 terminal flags, or None without an active table."""
    word = _RULES.get()
    return None if word is None else decode_terminal(word, error, stopped, unresolved)


def decision(phase, flags, retry):
    """Return a phase action, or -1 for invalid arguments; import native lazily."""
    if (not all(type(value) is int for value in (phase, flags, retry))
            or phase not in (0, 1) or retry not in (0, 1)
            or not 0 <= flags <= (15 if phase == 0 else 3)):
        return -1
    action = state(phase, flags, retry)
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
    return decode_state(_EXPECTED, phase, flags, retry)
