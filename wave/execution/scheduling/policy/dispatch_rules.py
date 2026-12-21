"""Validated native dispatch tables scoped to one scheduler invocation."""
from contextlib import contextmanager
from contextvars import ContextVar
import logging

_LOG = logging.getLogger(__name__)
_RULES = ContextVar('dispatch_rules', default=None)

# Compute the complete expected word independently of the native scalar exports.
_EXPECTED = (
    sum((3 if flags & 1 else 2 if flags & 2 else 1 if flags & 12 else 0)
        << (2 * flags) for flags in range(16))
    | (4 << 32)
    | sum((2 if flags & 2 else 3 if flags & 1 else 0)
          << (35 + 2 * flags) for flags in range(4))
    | sum((3 if index & 1 else 2 if index & 2 else 1 if index & 4 else 0)
          << (43 + 2 * index) for index in range(8))
)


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


def state(phase, flags, retry):
    """Decode validated dispatch arguments, or None without an active table."""
    word = _RULES.get()
    if word is None:
        return None
    if phase == 1:
        return (word >> (35 + 2 * flags)) & 3
    if flags == 8 and retry == 1:
        return (word >> 32) & 7
    return (word >> (2 * flags)) & 3


def terminal(error, stopped, unresolved):
    """Decode exact 0/1 terminal flags, or None without an active table."""
    word = _RULES.get()
    if word is None:
        return None
    index = error + 2 * stopped + 4 * unresolved
    return (word >> (43 + 2 * index)) & 3
