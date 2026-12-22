"""Identify the narrow interruption between review and the next lane's dispatch."""
import os

from native_decision import exact_int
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
    return exact_int(_native_call, 'ccc_carry_gap', lane, mask)


def _carry_gap(lane, mask):
    """Return lane when no file of the other lane exists, else None."""
    expected = 0 if mask else lane
    verdict = _native_gap(lane, mask)
    # Native missing, failed or disagreeing: the independent Python result wins.
    return (verdict if verdict == expected else expected) or None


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
