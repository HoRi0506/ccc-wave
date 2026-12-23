"""Identify the narrow interruption between review and the next lane's dispatch."""
import os

from native_decision import exact_int
from plan import digest, load
from reuse_rule import _valid_groups, partition, select_lane

try:
    from native_metrics import call as _native_call
except Exception:  # optional accelerator; Python remains authoritative
    _native_call = None

_PAIR_REUSE_TAG = 661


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


def _pair_inputs(rows, groups):
    """Return (first group mask, packed histories), or None if unrepresentable."""
    if type(rows) is not list or not all(
            type(row) is list and len(row) >= 4 for row in rows):
        return None
    if not _valid_groups(groups):
        return None
    lanes = partition(rows)
    if lanes is None:
        return None
    from carry_io import _pack  # local: only the native path needs the packer
    states = {lane: [[row[0], row[2], row[3]] for row in lanes[lane]]
              for lane in (1, 2)}
    words = _pack(states, 2)
    # Two lanes fit in the first word; anything beyond it cannot be passed on.
    if words is None or any(words[1:]):
        return None
    first = 0
    for lane in groups[0]:
        first |= 1 << (lane-1)
    return (first, words[0]) if 1 <= first <= 3 else None


def _native_reuse(folder, rows, groups):
    """Return the native pair verdict, or None when legacy rules must decide."""
    if _native_call is None:
        return None
    inputs = _pair_inputs(rows, groups)
    if inputs is None:
        return None
    first, histories = inputs
    verdict = exact_int(_native_call, 'ccc_retry_plan', 2, first,
                        _first_present(folder, 1), histories,
                        _first_present(folder, 2), 0, _PAIR_REUSE_TAG)
    return None if verdict == -1 else verdict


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
    verdict = _native_reuse(folder, frame['rows'], groups)
    if verdict is not None:
        # 0 means no reuse; an out-of-domain verdict is rejected the same way.
        return verdict if verdict in (1, 2) else None
    lane = select_lane(frame['rows'], groups, interrupted=True)
    if not lane:
        return None
    return _carry_gap(lane, _first_present(folder, 3-lane))
