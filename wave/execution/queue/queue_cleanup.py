"""Withdraw reviewed orphan tickets only. Never delete execution evidence."""
import os
import re

from addition_queue import index, store
from completion import current, locked
from plan import digest, load, require
from queue_display import publish
from queue_lease import state
from recovery_policy import removable
from session_scope import binding


_GENERATION = re.compile('[a-f0-9]{32}')


def watcher_active(pid):
    # A recycled PID can only defer withdrawal. Never signal or terminate a task.
    if pid is None:
        return False
    if type(pid) is not int or not 1 < pid <= 2147483647:
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        pass
    return True


def _registration(watched, recorded, eligible):
    """Use optional native output only when it exactly matches Python's decision."""
    expected = 1 if watched == recorded and eligible else 0
    try:
        import native_metrics
        result = native_metrics.call('ccc_registration', watched, recorded, eligible)
    except Exception:
        # Native support is optional; preserve the independently computed decision.
        return expected
    return result if type(result) is int and result == expected else expected


def candidate(parent, ticket, head, pending):
    status = state(parent, ticket, head, pending)
    if status != 'recoverable':
        return None
    path = parent/('.queue-' + ticket)
    try:
        record = load(path/'registration.json')
        if not isinstance(record, dict) or not isinstance(record.get('generation'), str):
            return None
        if not _GENERATION.fullmatch(record['generation']):
            return None
        watch = load(path/'watch.json')
        watched = int(watch is not None)
        recorded = int(record['watcher'] is not None)
        eligible = False
        if watched == recorded:
            eligible = bool(removable(status, watcher_active(record['watcher'])))
        # Only presence flags cross the native boundary, never a PID or generation.
        if _registration(watched, recorded, int(eligible)) == 1:
            return record['generation']
    except (OSError, ValueError, KeyError):
        pass
    return None


def _selection_mask(generations, inherited_mask):
    """Return a verified mask, or None when legacy list semantics are required."""
    width = len(generations)
    if width > 8:
        return None
    eligible = 0
    for i, item in enumerate(generations):
        if item is None:
            continue
        if type(item) is not str or not _GENERATION.fullmatch(item):
            return None
        eligible |= 1 << i
    # Valid strings are truthy. Normally inherited positions contain None, so
    # eligible equals eligible & ~inherited_mask. Preserve the original truthy
    # selection even when a caller supplies contradictory inherited bits.
    expected = eligible
    try:
        import native_metrics
        result = native_metrics.call('ccc_cleanup_mask', width, eligible, inherited_mask)
    except Exception:
        # Optional native failures preserve the independently computed selection.
        return expected
    return result if type(result) is int and result == expected else expected


def cleanup(parent, expected=None):
    with locked(parent):
        snap = load(parent/'plan.json')
        current(parent, snap)
        head = digest(snap)
        require(snap['scope']['session'] and binding(snap['plan'], parent) == snap['scope']
                and head == load(parent/'reserved.json'), 'queue scope changed')
        count, pending = index(parent)
        inherited = snap.get('queue_order', [])
        generations = []
        inherited_mask = 0
        for i, key in enumerate(pending):
            if key in inherited:
                inherited_mask |= 1 << i
                generations.append(None)
            else:
                generations.append(candidate(parent, key, head, pending))
        selection = _selection_mask(generations, inherited_mask)
        if selection is None:
            ranks = [i for i, item in enumerate(generations, 1) if item]
        else:
            ranks = [i + 1 for i in range(len(pending)) if selection & (1 << i)]
        sha = digest([str(parent), head, count, pending, generations])
        if expected is None:
            return dict(state='preview', positions=ranks, sha256=sha, waiting=len(pending))
        require(sha == expected and ranks, 'queue changed or no orphan tickets')
        if selection is None:
            kept = [key for key, item in zip(pending, generations) if item is None]
        else:
            kept = [key for i, key in enumerate(pending) if not selection & (1 << i)]
        store(parent, count, kept)
        publish(parent, kept)
        return dict(state='withdrawn', positions=ranks, waiting=len(kept))
