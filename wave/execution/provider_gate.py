"""Provider launch/reply gates and failure diagnostic precedence.

An optional native helper (native_metrics.call) is consulted, but every
native answer is checked against the Python reference result. Any missing
import, exception, None, bool, -1, non-exact-int or mismatched value falls
back to the Python result, so native code can never widen authority.
"""

import os

STOP = 0
PROCEED = 1
MALFORMED = 2

NO_REASON = 0
LOGIN_REQUIRED = 1
MODEL_UNAVAILABLE = 2

I64_MIN = -(1 << 63)
I64_MAX = (1 << 63) - 1


def _flag(value):
    return 1 if value else 0


def _native(name, *args):
    """Return an exact native i64 answer, or None when unusable."""
    try:
        from native_metrics import call
    except Exception:
        return None
    try:
        value = call(name, *args)
    except Exception:
        return None
    if type(value) is not int:
        return None
    if value < I64_MIN or value > I64_MAX or value == -1:
        return None
    return value


def _confirmed(name, expected, *args):
    """Use the native answer only when it equals the Python reference."""
    value = _native(name, *args)
    if value is None or value != expected:
        return expected
    return value


def peer_status(cancel, marker, phase, valid):
    """Return 0 stop, 2 malformed reply, or 1 proceed."""
    cancel, marker, valid = _flag(cancel), _flag(marker), _flag(valid)
    phase = 1 if phase == 1 else 0
    if cancel or marker:
        expected = STOP
    elif phase == 1 and not valid:
        expected = MALFORMED
    else:
        expected = PROCEED
    return _confirmed('ccc_peer', expected, cancel, marker, phase, valid)


def diagnostic(model, login):
    """Return 2 model_unavailable, 1 login_required, or 0 no reason."""
    model, login = _flag(model), _flag(login)
    if model:
        expected = MODEL_UNAVAILABLE
    elif login:
        expected = LOGIN_REQUIRED
    else:
        expected = NO_REASON
    return _confirmed('ccc_diagnostic', expected, model, login)


def _stop_flags(cancel, folder):
    """Sample cancellation once; check the STOP marker only if not cancelled."""
    cancelled = cancel.is_set()
    marker = False if cancelled else os.path.lexists(folder / 'STOP')
    return cancelled, marker


def launch_ready(cancel, folder):
    """True when a provider call may be launched."""
    cancelled, marker = _stop_flags(cancel, folder)
    return peer_status(cancelled, marker, 0, True) == PROCEED


def reply_ready(cancel, folder, reply):
    """True when not stopped and the reply is a dict."""
    cancelled, marker = _stop_flags(cancel, folder)
    valid = False if (cancelled or marker) else isinstance(reply, dict)
    return peer_status(cancelled, marker, 1, valid) == PROCEED
