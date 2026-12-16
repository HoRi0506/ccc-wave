"""Identify the narrow interruption between review and the next lane's dispatch."""
import os

from plan import digest, load
from reuse_rule import select_lane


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
    other = 3-lane
    if any(os.path.lexists(folder/f'{stage}-{other}{suffix}.json')
           for stage in ('work','review') for suffix in ('','-repair')):
        return None
    return lane
