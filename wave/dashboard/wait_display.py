"""Temporary wait reason shown in front of a lane brief.

Display only: calls, rows, receipts and lane state are never touched here.
"""
from contextlib import contextmanager
import logging

import frame_transport
import public_labels
from pulse import wire

_LOG = logging.getLogger(__name__)
_PULSE_VERSION = 6
_BRIEF_LIMIT = 48
_REASONS = {
    "memory": {"ko": "메모리 대기", "en": "Waiting for memory", "ja": "メモリ待ち"},
    "slot": {"ko": "실행 자리 대기", "en": "Waiting for slot", "ja": "空き枠待ち"},
}


def _pulse(live):
    data = getattr(live, "data", None)
    pulse = data.get("pulse") if isinstance(data, dict) else None
    return pulse if isinstance(pulse, dict) else None


def _briefs(live, lane):
    """Return the current brief list when it is well formed and has the lane."""
    pulse = _pulse(live)
    briefs = pulse.get("briefs") if pulse is not None else None
    if not isinstance(briefs, list):
        return None
    if not all(item is None or isinstance(item, str) for item in briefs):
        return None
    if type(lane) is not int or not 1 <= lane <= len(briefs):
        return None
    return briefs


def _supported(live):
    return bool(
        getattr(live, "socket", None)
        and getattr(live, "supports_pulse", None) == _PULSE_VERSION
        and getattr(live, "supports_briefs", False)
    )


def _label(locale, reason, brief):
    """Prefix the reason, keeping as much of a valid brief as fits."""
    prefix = _REASONS[reason].get(locale) if isinstance(locale, str) else None
    if prefix is None or not public_labels.valid_brief(prefix):
        return None
    if brief is None or not public_labels.valid_brief(brief):
        return prefix
    combined = f"{prefix} {brief.strip()}"[:_BRIEF_LIMIT].rstrip()
    return combined if public_labels.valid_brief(combined) else prefix


def _publish(live):
    try:
        with wire(live):
            frame_transport.publish(live)
    except (OSError, ValueError) as error:
        # Only the type is logged: the message may contain a path.
        _LOG.debug("wait display publish failed: %s", type(error).__name__)


def _replace(live, lane, reason):
    """Install the label; return (original, replacement) or None for a no-op."""
    if not _supported(live):
        return None
    briefs = _briefs(live, lane)
    if briefs is None:
        return None
    original = briefs[lane - 1]
    replacement = _label(_pulse(live).get("locale"), reason, original)
    if replacement is None:
        return None
    briefs[lane - 1] = replacement
    return original, replacement


def _restore(live, lane, change):
    """Undo our label unless another writer has already changed it."""
    original, replacement = change
    briefs = _briefs(live, lane)
    if briefs is not None and briefs[lane - 1] == replacement:
        briefs[lane - 1] = original


@contextmanager
def show(peers, lane, reason):
    """Show why a 1-based lane waits, without holding peers.lock in the body.

    reason is "memory" or "slot"; anything else raises ValueError. An
    unsupported display is a no-op, and send errors never reach the caller.
    """
    if reason not in _REASONS:
        raise ValueError("reason must be memory or slot")
    change = None
    try:
        with peers.lock:
            live = peers.live
            change = _replace(live, lane, reason)
            if change is not None:
                _publish(live)
        yield
    finally:
        if change is not None:
            with peers.lock:
                # Read again: the live view may have been replaced meanwhile.
                live = peers.live
                _restore(live, lane, change)
                if _supported(live) and _briefs(live, lane) is not None:
                    _publish(live)
