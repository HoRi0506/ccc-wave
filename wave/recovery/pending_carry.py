"""Identify the narrow interruption between review and the next lane's dispatch."""
import os

from plan import digest, load
from reuse_rule import select_lane

try:
    from native_metrics import call as _native_call
except Exception:  # optional accelerator; Python remains authoritative
    _native_call = None


def _first_present(folder, other):
    """Return the bit of the first existing file of the other lane, else 0."""
    bit = 1
    for stage in ('work','review'):
        for suffix in ('','-repair'):
            if os.path.lexists(folder/f'{stage}-{other}{suffix}.json'):
                return bit
            bit <<= 1
    return 0


def _native_gap(lane, mask):
    """Return the native verdict as an exact int, or None when unusable."""
    if _native_call is None:
        return None
    try:
        verdict = _native_call('ccc_carry_gap', lane, mask)
    except Exception:  # optional helper failures use the independent Python result
        return None
    return verdict if type(verdict) is int else None


def _carry_gap(lane, mask):
    """Return lane when no file of the other lane exists, else None."""
    expected = 0 if mask else lane
    verdict = _native_gap(lane, mask)
    if verdict is not None and verdict == expected:
        return verdict or None
    # Native missing, failed or disagreeing: the independent Python result wins.
    return expected or None


def approved_before_dispatch(folder, old, frame, groups):
    pulse = frame.get('pulse', {})
    calls = frame['calls']
    if (frame['revision'] != 1 or pulse.get('interruption') != 1
            or not old.get('execution_order') or pulse.get('call_counts') != [calls]*3):
        return None
    marker = folder/'interrupted.json'
    if not marker.is_file() or marker.is_symlink():
        return None
    interrupted = load(marker)
    if interrupted.get('head') != digest(old) or interrupted.get('phase') != 'go':
        return None
    lane = select_lane(frame['rows'], groups, interrupted=True)
    if not lane:
        return None
    return _carry_gap(lane, _first_present(folder, 3-lane))
